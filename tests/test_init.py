"""Tests for Entity State Tracker integration setup, unload, and card install."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.debounce import Debouncer
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components import entity_state_tracker as _init_module
from custom_components.entity_state_tracker import (
    _CARD_INSTALLED_KEY,
    CARD_URL,
    PLATFORMS,
    _async_install_card,
    _async_purge_orphaned_storage,
    _async_register_lovelace_resource,
    _async_update_options,
    _get_version,
    async_remove_entry,
    async_setup,
    async_unload_entry,
    disable_orphaned_entities,
)
from custom_components.entity_state_tracker.const import DOMAIN

CARD_FILENAME = "entity-state-tracker-card.js"

# Read the version straight from the manifest so a version bump never breaks
# these tests (the point is to check _get_version reflects the manifest, not to
# pin a literal). Same source _get_version reads.
_MANIFEST = Path(_init_module.__file__).parent / "manifest.json"
MANIFEST_VERSION = json.loads(_MANIFEST.read_text())["version"]


@pytest.fixture(autouse=True)
def _offline_recorder():
    """Patch the recorder query so first_refresh works offline (returns empty)."""
    with patch(
        "custom_components.entity_state_tracker.coordinator.query_recorder",
        new=AsyncMock(return_value=[]),
    ):
        yield


# --------------------------------------------------------------------------- #
# Full setup / unload lifecycle
# --------------------------------------------------------------------------- #


async def test_full_setup_entry(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """A full async_setup drives coordinator, platforms, services, and card."""
    specific_config_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.entity_state_tracker._async_install_card",
            new=AsyncMock(),
        ),
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            new=AsyncMock(),
        ) as mock_forward,
    ):
        assert await hass.config_entries.async_setup(specific_config_entry.entry_id)
        await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][specific_config_entry.entry_id]
    assert coordinator.entity_id == "climate.living_room"
    mock_forward.assert_called_once_with(specific_config_entry, PLATFORMS)


async def test_setup_survives_card_install_failure(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """A card-install exception must NOT fail entry setup (cosmetic subsystem).

    _async_install_card reads manifest.json via _get_version with no inner
    guard, so a corrupt/unreadable bundled manifest raises out of it. Since the
    coordinator + platforms are already wired by then, letting it propagate
    would tear down a healthy tracker over a cosmetic card. The call is wrapped
    so it degrades to a logged warning instead.
    """
    specific_config_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.entity_state_tracker._async_install_card",
            new=AsyncMock(side_effect=OSError("corrupt manifest")),
        ),
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            new=AsyncMock(),
        ),
    ):
        # Setup returns True (entry healthy) despite the card installer raising.
        assert await hass.config_entries.async_setup(specific_config_entry.entry_id)
        await hass.async_block_till_done()

    # The tracker's coordinator is wired and live — not torn down.
    assert specific_config_entry.entry_id in hass.data[DOMAIN]


async def test_async_update_options_reloads(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """_async_update_options reloads the config entry."""
    specific_config_entry.add_to_hass(hass)

    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock()
    ) as mock_reload:
        await _async_update_options(hass, specific_config_entry)

    mock_reload.assert_awaited_once_with(specific_config_entry.entry_id)


async def test_unload_last_entry_removes_card_key(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """Unloading the only entry removes the card-installed key."""
    specific_config_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.entity_state_tracker._async_install_card",
            new=AsyncMock(),
        ),
        patch.object(
            hass.config_entries, "async_forward_entry_setups", new=AsyncMock()
        ),
    ):
        await hass.config_entries.async_setup(specific_config_entry.entry_id)
        await hass.async_block_till_done()

    hass.data[DOMAIN][_CARD_INSTALLED_KEY] = "0.1.0-abc"

    with patch.object(
        hass.config_entries,
        "async_unload_platforms",
        new=AsyncMock(return_value=True),
    ):
        result = await async_unload_entry(hass, specific_config_entry)

    assert result is True
    assert specific_config_entry.entry_id not in hass.data[DOMAIN]
    assert _CARD_INSTALLED_KEY not in hass.data[DOMAIN]


async def test_unload_runs_coordinator_shutdown_once(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """F-61: the base coordinator registers shutdown itself; no second call."""
    from custom_components.entity_state_tracker.coordinator import (
        EntityStateTrackerCoordinator,
    )

    specific_config_entry.add_to_hass(hass)
    shutdown = AsyncMock()
    with (
        patch.object(EntityStateTrackerCoordinator, "async_shutdown", shutdown),
        patch(
            "custom_components.entity_state_tracker._async_install_card",
            new=AsyncMock(),
        ),
        patch.object(
            hass.config_entries, "async_forward_entry_setups", new=AsyncMock()
        ),
        patch.object(
            hass.config_entries,
            "async_unload_platforms",
            new=AsyncMock(return_value=True),
        ),
        # shutdown is mocked, so nothing would cancel the at-start refresh timer
        patch.object(Debouncer, "async_schedule_call"),
    ):
        await hass.config_entries.async_setup(specific_config_entry.entry_id)
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(specific_config_entry.entry_id)

    shutdown.assert_awaited_once()


async def test_unload_last_entry_clears_recorder_off_issue(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """G-01: the domain-wide recorder_off issue + flag go with the last tracker."""
    from homeassistant.helpers import issue_registry as ir

    specific_config_entry.add_to_hass(hass)
    specific_config_entry.mock_state(hass, ConfigEntryState.LOADED)
    other = MockConfigEntry(domain=DOMAIN, entry_id="other_tracker")
    other.add_to_hass(hass)
    other.mock_state(hass, ConfigEntryState.LOADED)
    hass.data.setdefault(DOMAIN, {})

    hass.data[DOMAIN]["recorder_off"] = True
    ir.async_create_issue(
        hass,
        DOMAIN,
        "recorder_off",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="recorder_off",
    )
    registry = ir.async_get(hass)

    with patch.object(
        hass.config_entries, "async_unload_platforms", new=AsyncMock(return_value=True)
    ):
        # Another tracker still loaded: the issue stays.
        await async_unload_entry(hass, other)
        assert registry.async_get_issue(DOMAIN, "recorder_off") is not None
        assert hass.data[DOMAIN]["recorder_off"] is True
        other.mock_state(hass, ConfigEntryState.NOT_LOADED)

        await async_unload_entry(hass, specific_config_entry)

    assert registry.async_get_issue(DOMAIN, "recorder_off") is None
    assert "recorder_off" not in hass.data[DOMAIN]


async def test_unload_entry_clears_frame_fail_issue(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """async_unload_entry actually clears a live frame-fail Repair issue.

    Guards the WIRING (not just the coordinator method): a regression dropping
    the clear_all_frame_fail_issues() call from async_unload_entry would leave
    the issue stranded. We seed a real issue + streak on the live coordinator,
    then unload and assert it's gone.
    """
    from homeassistant.helpers import issue_registry as ir

    specific_config_entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.entity_state_tracker._async_install_card",
            new=AsyncMock(),
        ),
        patch.object(
            hass.config_entries, "async_forward_entry_setups", new=AsyncMock()
        ),
    ):
        await hass.config_entries.async_setup(specific_config_entry.entry_id)
        await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][specific_config_entry.entry_id]
    coordinator._frame_fail_streak["24h"] = 10
    coordinator._raise_frame_fail_issue("24h", 10)
    issue_id = f"frame_fail_{specific_config_entry.entry_id}_24h"
    reg = ir.async_get(hass)
    assert reg.async_get_issue(DOMAIN, issue_id) is not None

    with patch.object(
        hass.config_entries,
        "async_unload_platforms",
        new=AsyncMock(return_value=True),
    ):
        await async_unload_entry(hass, specific_config_entry)

    assert reg.async_get_issue(DOMAIN, issue_id) is None


async def test_unload_with_second_loaded_entry_keeps_card_key(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """A second LOADED entry keeps the card key after one unloads."""
    specific_config_entry.add_to_hass(hass)
    all_states_config_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.entity_state_tracker._async_install_card",
            new=AsyncMock(),
        ),
        patch.object(
            hass.config_entries, "async_forward_entry_setups", new=AsyncMock()
        ),
    ):
        await hass.config_entries.async_setup(specific_config_entry.entry_id)
        await hass.async_block_till_done()
    # Mark the sibling entry LOADED so the remaining-entries check finds it,
    # without driving a second full setup (which would need its own teardown).
    all_states_config_entry.mock_state(hass, ConfigEntryState.LOADED)

    hass.data[DOMAIN][_CARD_INSTALLED_KEY] = "0.1.0-abc"

    with patch.object(
        hass.config_entries,
        "async_unload_platforms",
        new=AsyncMock(return_value=True),
    ):
        result = await async_unload_entry(hass, specific_config_entry)

    assert result is True
    # The other entry is still LOADED, so the card key survives.
    assert _CARD_INSTALLED_KEY in hass.data[DOMAIN]


async def test_unload_failure_keeps_entry(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """A failed platform unload leaves the coordinator in hass.data."""
    specific_config_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.entity_state_tracker._async_install_card",
            new=AsyncMock(),
        ),
        patch.object(
            hass.config_entries, "async_forward_entry_setups", new=AsyncMock()
        ),
    ):
        await hass.config_entries.async_setup(specific_config_entry.entry_id)
        await hass.async_block_till_done()

    with patch.object(
        hass.config_entries,
        "async_unload_platforms",
        new=AsyncMock(return_value=False),
    ):
        result = await async_unload_entry(hass, specific_config_entry)

    assert result is False
    assert specific_config_entry.entry_id in hass.data[DOMAIN]


async def test_remove_entry_deletes_ledger_file(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """async_remove_entry constructs a store with the correct entry_id and calls remove()."""
    with patch(
        "custom_components.entity_state_tracker.EntityStateTrackerStore",
        autospec=True,
    ) as MockStore:
        MockStore.return_value.remove = AsyncMock()
        await async_remove_entry(hass, specific_config_entry)

    MockStore.assert_called_once_with(hass, specific_config_entry.entry_id)
    MockStore.return_value.remove.assert_awaited_once()


def _storage_resources(items):
    from homeassistant.components.lovelace.resources import (
        ResourceStorageCollection,
    )

    resources = MagicMock(spec=ResourceStorageCollection)
    resources.loaded = False
    resources.async_load = AsyncMock()
    resources.async_items.return_value = items
    resources.async_delete_item = AsyncMock()
    return resources


async def test_remove_last_entry_removes_auto_added_resource(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """P-11: the last removal deletes only our exact auto-added resource URL."""
    resources = _storage_resources(
        [
            {"id": "ours", "url": f"{CARD_URL}?automatically-added&0.3.0-abcd1234"},
            {"id": "manual", "url": f"{CARD_URL}?0.3.0"},
            {"id": "other", "url": "/local/other-card.js?automatically-added&1"},
        ]
    )
    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await async_remove_entry(hass, specific_config_entry)

    resources.async_load.assert_awaited_once()
    resources.async_delete_item.assert_awaited_once_with("ours")


async def test_remove_entry_keeps_resource_while_others_remain(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """Another tracker still uses the card: the resource stays."""
    MockConfigEntry(domain=DOMAIN, entry_id="still_here").add_to_hass(hass)
    resources = _storage_resources(
        [{"id": "ours", "url": f"{CARD_URL}?automatically-added&1"}]
    )
    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await async_remove_entry(hass, specific_config_entry)

    resources.async_delete_item.assert_not_called()


async def test_remove_last_entry_yaml_mode_untouched(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """YAML-mode (or absent) resources are never touched."""
    resources = MagicMock()  # not a ResourceStorageCollection
    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await async_remove_entry(hass, specific_config_entry)

    resources.async_items.assert_not_called()


async def test_remove_last_entry_resource_failure_is_logged(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry, caplog
) -> None:
    """A loaded collection that fails to delete only logs a warning."""
    resources = _storage_resources(
        [{"id": "ours", "url": f"{CARD_URL}?automatically-added&1"}]
    )
    resources.loaded = True
    resources.async_delete_item = AsyncMock(side_effect=RuntimeError("boom"))
    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    with caplog.at_level(logging.WARNING):
        await async_remove_entry(hass, specific_config_entry)

    resources.async_load.assert_not_called()
    assert "Could not remove Lovelace resource" in caplog.text


# --------------------------------------------------------------------------- #
# _async_purge_orphaned_storage
# --------------------------------------------------------------------------- #


async def test_purge_orphaned_storage_deletes_unknown_file(
    hass: HomeAssistant, tmp_path
) -> None:
    """An orphaned .storage file (no matching config entry) is deleted."""
    storage_dir = tmp_path / ".storage"
    storage_dir.mkdir()
    orphan = storage_dir / "entity_state_tracker.deadbeef"
    orphan.write_text("{}")

    with patch.object(hass.config, "path", return_value=str(tmp_path / ".storage")):
        await _async_purge_orphaned_storage(hass)

    assert not orphan.exists()


async def test_purge_orphaned_storage_keeps_quarantine_and_backup_files(
    hass: HomeAssistant, tmp_path
) -> None:
    """HA's .corrupt.<ts> quarantine and a user .bak copy are never purged (F-01)."""
    storage_dir = tmp_path / ".storage"
    storage_dir.mkdir()
    kept = [
        storage_dir / "entity_state_tracker.deadbeef.corrupt.2026-12-08T20:15:14+00:00",
        storage_dir / "entity_state_tracker.deadbeef.bak",
    ]
    orphan = storage_dir / "entity_state_tracker.deadbeef"
    for p in (*kept, orphan):
        p.write_text("{}")

    with patch.object(hass.config, "path", return_value=str(storage_dir)):
        await _async_purge_orphaned_storage(hass)

    assert all(p.exists() for p in kept)
    assert not orphan.exists()


async def test_purge_orphaned_storage_keeps_active_entry_file(
    hass: HomeAssistant, tmp_path, specific_config_entry: MockConfigEntry
) -> None:
    """A .storage file whose suffix matches a registered entry is NOT deleted."""
    specific_config_entry.add_to_hass(hass)
    storage_dir = tmp_path / ".storage"
    storage_dir.mkdir()
    active = storage_dir / f"entity_state_tracker.{specific_config_entry.entry_id}"
    active.write_text("{}")

    with patch.object(hass.config, "path", return_value=str(storage_dir)):
        await _async_purge_orphaned_storage(hass)

    assert active.exists()


async def test_purge_orphaned_storage_no_storage_dir(
    hass: HomeAssistant, tmp_path
) -> None:
    """Missing .storage directory is handled gracefully (no error)."""
    missing = tmp_path / ".storage_nonexistent"
    with patch.object(hass.config, "path", return_value=str(missing)):
        await _async_purge_orphaned_storage(hass)  # must not raise


async def test_purge_orphaned_storage_oserror_warns(
    hass: HomeAssistant, tmp_path, caplog
) -> None:
    """An OSError during unlink logs a warning and does not raise."""
    storage_dir = tmp_path / ".storage"
    storage_dir.mkdir()
    orphan = storage_dir / "entity_state_tracker.deadbeef"
    orphan.write_text("{}")

    def _raise(missing_ok=False):
        raise OSError("permission denied")

    with (
        patch.object(hass.config, "path", return_value=str(storage_dir)),
        patch("pathlib.Path.unlink", side_effect=_raise),
        caplog.at_level(logging.WARNING),
    ):
        await _async_purge_orphaned_storage(hass)

    assert "could not remove orphaned storage file" in caplog.text


# --------------------------------------------------------------------------- #
# disable_orphaned_entities — a frame toggled off strands its per-frame sensors
# as restored/unavailable forever (the "this_month stuck unavailable" bug). We
# DISABLE the orphan (history preserved), never remove it (removal would purge
# the recorder history + statistics). A user-disabled entity is left alone; a
# re-enabled frame is un-disabled.
# --------------------------------------------------------------------------- #


async def test_disable_orphaned_entity_not_in_valid_set(hass: HomeAssistant) -> None:
    """An orphan (unique_id not in the live set) is DISABLED, not removed."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.entity_state_tracker.helpers import unique_id

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    keep = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        unique_id(entry.entry_id, "today", "duration"),
        config_entry=entry,
    )
    orphan = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        unique_id(entry.entry_id, "month", "duration"),
        config_entry=entry,
    )

    disable_orphaned_entities(hass, entry, "sensor", {keep.unique_id})

    # Orphan still EXISTS (history kept) but is disabled by the integration;
    # the live frame is untouched.
    assert registry.async_get(orphan.entity_id) is not None
    assert (
        registry.async_get(orphan.entity_id).disabled_by
        == er.RegistryEntryDisabler.INTEGRATION
    )
    assert registry.async_get(keep.entity_id).disabled_by is None


async def test_disable_orphaned_preserves_user_disabled(hass: HomeAssistant) -> None:
    """A USER-disabled entity is left alone even if not in the valid set."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.entity_state_tracker.helpers import unique_id

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    ent = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        unique_id(entry.entry_id, "month", "duration"),
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )

    # Not in the valid set (frame off), but user-disabled → must stay USER.
    disable_orphaned_entities(hass, entry, "sensor", set())

    assert (
        registry.async_get(ent.entity_id).disabled_by == er.RegistryEntryDisabler.USER
    )


async def test_disable_orphaned_reenables_on_frame_return(hass: HomeAssistant) -> None:
    """An entity WE disabled is re-enabled when its frame comes back."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.entity_state_tracker.helpers import unique_id

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    uid = unique_id(entry.entry_id, "month", "duration")
    ent = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        uid,
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )

    # Frame re-enabled → its unique_id is valid again → we un-disable it.
    disable_orphaned_entities(hass, entry, "sensor", {uid})

    assert registry.async_get(ent.entity_id).disabled_by is None


async def test_disable_orphaned_respects_pref_disable_new_entities(
    hass: HomeAssistant,
) -> None:
    """G-04: HA's own pref-disabled new entities are not re-enabled."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.entity_state_tracker.helpers import unique_id

    entry = MockConfigEntry(domain=DOMAIN, pref_disable_new_entities=True)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    uid = unique_id(entry.entry_id, "month", "duration")
    # HA core registers it disabled_by=INTEGRATION because of the preference.
    ent = registry.async_get_or_create("sensor", DOMAIN, uid, config_entry=entry)
    assert ent.disabled_by == er.RegistryEntryDisabler.INTEGRATION

    disable_orphaned_entities(hass, entry, "sensor", {uid})

    assert (
        registry.async_get(ent.entity_id).disabled_by
        == er.RegistryEntryDisabler.INTEGRATION
    )


async def test_disable_orphaned_noop_on_unchanged(hass: HomeAssistant) -> None:
    """When the valid set equals the registered set, nothing is disabled."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.entity_state_tracker.helpers import unique_id

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    uids = {unique_id(entry.entry_id, f, "duration") for f in ("today", "yesterday")}
    for u in uids:
        registry.async_get_or_create("sensor", DOMAIN, u, config_entry=entry)

    disable_orphaned_entities(hass, entry, "sensor", uids)

    for u in uids:
        e = next(
            x
            for x in er.async_entries_for_config_entry(registry, entry.entry_id)
            if x.unique_id == u
        )
        assert e.disabled_by is None


async def test_disable_orphaned_ignores_other_platform(hass: HomeAssistant) -> None:
    """A binary_sensor entry is untouched when disabling for the sensor platform."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.entity_state_tracker.helpers import unique_id

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    other = registry.async_get_or_create(
        "binary_sensor",
        DOMAIN,
        unique_id(entry.entry_id, "today", "compliant"),
        config_entry=entry,
    )

    disable_orphaned_entities(hass, entry, "sensor", set())

    assert registry.async_get(other.entity_id).disabled_by is None


async def test_async_setup_calls_purge(hass: HomeAssistant) -> None:
    """async_setup calls _async_purge_orphaned_storage."""
    with patch(
        "custom_components.entity_state_tracker._async_purge_orphaned_storage",
        new=AsyncMock(),
    ) as mock_purge:
        assert await async_setup(hass, {})
    mock_purge.assert_awaited_once_with(hass)


async def test_async_setup_component_returns_true(hass: HomeAssistant) -> None:
    """The YAML-level async_setup is a no-op returning True."""
    assert await async_setup_component(hass, DOMAIN, {})


def test_platforms_defined() -> None:
    """SENSOR and BINARY_SENSOR are the declared platforms."""
    from homeassistant.const import Platform

    assert Platform.SENSOR in PLATFORMS
    assert Platform.BINARY_SENSOR in PLATFORMS
    assert len(PLATFORMS) == 2


# --------------------------------------------------------------------------- #
# _get_version
# --------------------------------------------------------------------------- #


async def test_get_version_with_card_appends_md5(hass: HomeAssistant) -> None:
    """When the card JS exists, the version gets an 8-char md5 suffix."""
    version = await hass.async_add_executor_job(_get_version)
    base, _, digest = version.partition("-")
    assert base == MANIFEST_VERSION
    # The frontend card ships with the integration, so a hash is appended.
    assert len(digest) == 8
    assert all(c in "0123456789abcdef" for c in digest)


async def test_get_version_without_card(hass: HomeAssistant) -> None:
    """When the card JS is missing, the bare manifest version is returned."""
    real_exists = Path.exists

    def _fake_exists(self):
        if self.name == CARD_FILENAME:
            return False
        return real_exists(self)

    with patch("pathlib.Path.exists", _fake_exists):
        version = await hass.async_add_executor_job(_get_version)

    assert version == MANIFEST_VERSION


# --------------------------------------------------------------------------- #
# _async_install_card
# --------------------------------------------------------------------------- #


async def test_install_card_skips_when_same_version(hass: HomeAssistant) -> None:
    """Card install short-circuits when the installed version matches."""
    hass.data.setdefault(DOMAIN, {})[_CARD_INSTALLED_KEY] = "1.2.3"

    with (
        patch(
            "custom_components.entity_state_tracker._get_version",
            return_value="1.2.3",
        ),
        patch(
            "custom_components.entity_state_tracker._async_register_lovelace_resource",
            new=AsyncMock(),
        ) as mock_register,
    ):
        await _async_install_card(hass)

    mock_register.assert_not_called()


async def test_install_card_warns_and_pops_when_js_missing(
    hass: HomeAssistant, caplog
) -> None:
    """A missing JS source warns, skips, and clears the claimed key."""
    hass.data.setdefault(DOMAIN, {})

    with (
        patch(
            "custom_components.entity_state_tracker._get_version",
            return_value="9.9.9",
        ),
        patch("pathlib.Path.exists", return_value=False),
        caplog.at_level(logging.WARNING),
    ):
        await _async_install_card(hass)

    assert "Card JS not found" in caplog.text
    assert _CARD_INSTALLED_KEY not in hass.data[DOMAIN]


async def test_install_card_registers_resource(hass: HomeAssistant) -> None:
    """Happy path registers the Lovelace resource; the route is async_setup's."""
    hass.data.setdefault(DOMAIN, {})
    mock_http = MagicMock()
    mock_http.async_register_static_paths = AsyncMock()
    hass.http = mock_http

    with (
        patch(
            "custom_components.entity_state_tracker._get_version",
            return_value="1.0.0",
        ),
        patch("pathlib.Path.exists", return_value=True),
        patch(
            "custom_components.entity_state_tracker._async_register_lovelace_resource",
            new=AsyncMock(),
        ) as mock_register,
    ):
        await _async_install_card(hass)

    mock_http.async_register_static_paths.assert_not_called()
    mock_register.assert_awaited_once()
    assert hass.data[DOMAIN][_CARD_INSTALLED_KEY] == "1.0.0"


async def test_async_setup_serves_card_without_entries(hass: HomeAssistant) -> None:
    """G-07: the card route exists from integration load, with zero entries.

    The Lovelace resource persists across restarts, so registering the route
    only after a successful first refresh 404s the card while entries retry.
    """
    mock_http = MagicMock()
    mock_http.async_register_static_paths = AsyncMock()
    hass.http = mock_http

    assert await async_setup(hass, {})

    (configs,) = mock_http.async_register_static_paths.await_args.args
    assert [c.url_path for c in configs] == [CARD_URL]
    assert configs[0].path.endswith(f"frontend/{CARD_FILENAME}")


async def test_async_setup_survives_static_path_failure(
    hass: HomeAssistant, caplog
) -> None:
    """A static-path failure is logged, never fails the integration."""
    mock_http = MagicMock()
    mock_http.async_register_static_paths = AsyncMock(side_effect=RuntimeError("x"))
    hass.http = mock_http

    with caplog.at_level(logging.WARNING):
        assert await async_setup(hass, {})

    assert "Could not serve card" in caplog.text


async def test_async_setup_without_http(hass: HomeAssistant) -> None:
    """http is only an after_dependency; its absence is tolerated."""
    hass.http = None
    assert await async_setup(hass, {})


async def test_install_card_pops_key_on_register_failure(
    hass: HomeAssistant, caplog
) -> None:
    """A Lovelace-resource failure warns and clears the claimed key."""
    hass.data.setdefault(DOMAIN, {})
    mock_http = MagicMock()
    mock_http.async_register_static_paths = AsyncMock()
    hass.http = mock_http

    with (
        patch(
            "custom_components.entity_state_tracker._get_version",
            return_value="1.0.0",
        ),
        patch("pathlib.Path.exists", return_value=True),
        patch(
            "custom_components.entity_state_tracker._async_register_lovelace_resource",
            new=AsyncMock(side_effect=RuntimeError("boom")),
        ),
        caplog.at_level(logging.WARNING),
    ):
        await _async_install_card(hass)

    assert "Failed to register Lovelace resource" in caplog.text
    assert _CARD_INSTALLED_KEY not in hass.data[DOMAIN]


# --------------------------------------------------------------------------- #
# _async_register_lovelace_resource
# --------------------------------------------------------------------------- #


async def test_register_resource_creates_when_empty(hass: HomeAssistant) -> None:
    """Loads the collection and creates a new resource when none exists."""
    from homeassistant.components.lovelace.resources import (
        ResourceStorageCollection,
    )

    resources = MagicMock(spec=ResourceStorageCollection)
    resources.loaded = False
    resources.async_load = AsyncMock()
    resources.async_items.return_value = []
    resources.async_create_item = AsyncMock()

    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await _async_register_lovelace_resource(hass, "1.2.3")

    resources.async_load.assert_awaited_once()
    resources.async_create_item.assert_awaited_once()


async def test_register_resource_already_loaded_skips_load(
    hass: HomeAssistant,
) -> None:
    """A pre-loaded collection is not reloaded."""
    from homeassistant.components.lovelace.resources import (
        ResourceStorageCollection,
    )

    resources = MagicMock(spec=ResourceStorageCollection)
    resources.loaded = True
    resources.async_load = AsyncMock()
    resources.async_items.return_value = []
    resources.async_create_item = AsyncMock()

    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await _async_register_lovelace_resource(hass, "1.2.3")

    resources.async_load.assert_not_called()
    resources.async_create_item.assert_awaited_once()


async def test_register_resource_yaml_mode_logs_manual_add(
    hass: HomeAssistant, caplog
) -> None:
    """A non-storage (YAML) collection cannot be created → INFO manual-add log."""
    resources = MagicMock()  # not spec=ResourceStorageCollection → isinstance False
    resources.loaded = True
    resources.async_load = AsyncMock()
    resources.async_items.return_value = []
    resources.async_create_item = AsyncMock()

    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await _async_register_lovelace_resource(hass, "1.0.0")

    resources.async_create_item.assert_not_called()
    assert "YAML resource mode" in caplog.text


async def test_register_resource_updates_existing_version_bump(
    hass: HomeAssistant,
) -> None:
    """An existing resource with an old URL is updated to the current version."""
    from homeassistant.components.lovelace.resources import (
        ResourceStorageCollection,
    )

    version = "2.0.0"
    expected = f"{CARD_URL}?automatically-added&{version}"
    old_url = f"{CARD_URL}?automatically-added&1.0.0"

    resources = MagicMock(spec=ResourceStorageCollection)
    resources.loaded = True
    resources.async_load = AsyncMock()
    resources.async_items.return_value = [{"id": "res_1", "url": old_url}]
    resources.async_update_item = AsyncMock()
    resources.async_delete_item = AsyncMock()

    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await _async_register_lovelace_resource(hass, version)

    resources.async_update_item.assert_awaited_once_with(
        "res_1", {"res_type": "module", "url": expected}
    )
    resources.async_delete_item.assert_not_called()


async def test_register_resource_removes_duplicates(hass: HomeAssistant) -> None:
    """Duplicate resources are deleted, keeping only the first."""
    from homeassistant.components.lovelace.resources import (
        ResourceStorageCollection,
    )

    version = "3.0.0"
    url = f"{CARD_URL}?automatically-added&{version}"

    resources = MagicMock(spec=ResourceStorageCollection)
    resources.loaded = True
    resources.async_load = AsyncMock()
    resources.async_items.return_value = [
        {"id": "res_1", "url": url},
        {"id": "res_2", "url": url},
    ]
    resources.async_delete_item = AsyncMock()
    resources.async_update_item = AsyncMock()

    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await _async_register_lovelace_resource(hass, version)

    resources.async_delete_item.assert_awaited_once_with("res_2")
    # First already current — no update.
    resources.async_update_item.assert_not_called()


async def test_register_resource_non_storage_inplace_url_update(
    hass: HomeAssistant,
) -> None:
    """Non-storage collection updates the existing dict URL in place."""
    version = "4.0.0"
    old_url = f"{CARD_URL}?automatically-added&1.0.0"
    expected = f"{CARD_URL}?automatically-added&{version}"

    resources = MagicMock()  # not spec=ResourceStorageCollection → isinstance False
    resources.loaded = True
    resources.async_load = AsyncMock()
    existing = {"id": "res_1", "url": old_url}
    resources.async_items.return_value = [existing]

    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await _async_register_lovelace_resource(hass, version)

    assert existing["url"] == expected


async def test_register_resource_non_storage_duplicates_not_deleted(
    hass: HomeAssistant,
) -> None:
    """Non-storage collection with duplicates: loop runs but isinstance is False.

    Covers the ``for r in existing[1:]`` loop body executing while the
    ResourceStorageCollection isinstance guard is False, so no delete fires.
    """
    version = "5.0.0"
    url = f"{CARD_URL}?automatically-added&{version}"

    resources = MagicMock()  # not spec=ResourceStorageCollection → isinstance False
    resources.loaded = True
    resources.async_load = AsyncMock()
    resources.async_items.return_value = [
        {"id": "res_1", "url": url},
        {"id": "res_2", "url": url},
    ]
    resources.async_delete_item = AsyncMock()

    hass.data["lovelace"] = MagicMock()
    hass.data["lovelace"].resources = resources

    await _async_register_lovelace_resource(hass, version)

    resources.async_delete_item.assert_not_called()


async def test_register_resource_yaml_mode_guard(hass: HomeAssistant, caplog) -> None:
    """YAML-mode: hass.data['lovelace'].resources missing → INFO log, no raise."""
    hass.data.pop("lovelace", None)

    with caplog.at_level(logging.INFO):
        await _async_register_lovelace_resource(hass, "1.0.0")

    assert "Could not auto-register Lovelace resource" in caplog.text


async def test_register_resource_yaml_mode_attribute_error(
    hass: HomeAssistant, caplog
) -> None:
    """A lovelace object without .resources also hits the guard (AttributeError)."""

    class _NoResources:
        pass

    hass.data["lovelace"] = _NoResources()

    with caplog.at_level(logging.INFO):
        await _async_register_lovelace_resource(hass, "1.0.0")

    assert "Could not auto-register Lovelace resource" in caplog.text
