/**
 * Entity State Tracker Card
 * Custom Lovelace card for the Home Assistant Entity State Tracker integration.
 *
 * Renders the per-frame duration / breakdown sensors this integration emits as
 * one of three charts (bars | pie | table). One self-contained file, vanilla
 * LitElement via the home-assistant-main prototype. UI text lives in
 * CARD_STRINGS below and renders in the user's HA language (t()).
 */

const CARD_VERSION = "0.3.1";

// Every user-visible string the card renders. `{name}` = interpolated value.
// Count-bearing strings are plural families `<base>_<category>`, one key per
// CLDR plural category of the locale (Intl.PluralRules); `_other` is required.
// All 29 integration locales ship here, each with the same key set and
// placeholders as `en` (a test enforces it). Entity ids, state values and
// frame labels are NOT in here: HA / the backend already localize those.
export const CARD_STRINGS = {
  en: {
    card_description:
      "Time-in-state and transition metrics per frame — bars, pie, or table.",
    error_no_tracker_id:
      "You must define a 'tracker_id' in the card configuration.",
    error_unknown_chart: "Unknown chart type '{chart}' (use bars|pie|table).",
    not_configured: "Card not configured.",
    no_sensors: "No Entity State Tracker sensors found for this tracker.",
    sensors_unavailable: "This tracker's sensors are unavailable right now.",
    no_frames_match: "No frames match the configured filter.",
    members_heading: "Members · live state",
    entity_unavailable: "unavailable",
    state_unknown: "unknown",
    tracking_unavailable: "Tracking: {name} · unavailable",
    tracking_now: "Tracking: {name} · now {state}",
    since_time: "since {time}",
    changed_min_ago_one: "changed {n} min ago",
    changed_min_ago_other: "changed {n} min ago",
    changed_h_ago_one: "changed {n} h ago",
    changed_h_ago_other: "changed {n} h ago",
    changed_d_ago_one: "changed {n} d ago",
    changed_d_ago_other: "changed {n} d ago",
    data_since: "since {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} visit",
    visits_other: "{count} visits",
    tooltip_avg: "avg {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "avg {duration} per visit",
    tracked_states_group: "tracked states",
    tracked_slice: "tracked",
    compliance_met: "Compliant · {pct}",
    compliance_unmet: "Not compliant · {pct}",
    compliance_score: "compliance {pct}",
    tracked_state_line: "Tracked state: {states}",
    tracked_states_line: "Tracked states: {states}",
    compliance_target: "Compliance target ≥ {threshold}%",
    compliance: "Compliance",
    column_frame: "Frame",
    column_duration: "Duration",
    slice_no_data: "No data",
    slice_untracked: "other",
    more_states_one: "… {count} more",
    more_states_other: "… {count} more",
    editor_tracker: "Tracker",
    editor_tracker_not_found: "{id} (not found)",
    editor_no_trackers:
      "No Entity State Tracker trackers found. Add one via Settings → Devices & Services first.",
    editor_tracker_hint:
      "Pick the tracker to show — the card finds all its frames automatically.",
    editor_chart: "Chart",
    editor_chart_bars: "Bars (one row per frame)",
    editor_chart_pie: "Pie (a donut per frame)",
    editor_chart_table: "Table (states grouped by frame)",
    editor_frames: "Frames",
    editor_frames_hint:
      "Which frames to show (pie draws one donut each). None checked = all frames.",
    editor_compliance_pie: "Show compliance gauge",
    editor_compliance_pie_hint:
      "Adds a compliance-score gauge (green when the target is met, red when not) beside the state pie.",
    editor_group_members: "Show group members",
    editor_group_members_hint:
      "The tracked entity is a group — list its members with their current live state below the chart. Shows live states only, not tracked history.",
    editor_show_states: "Show per-state breakdown",
    editor_show_states_hint:
      "Adds a per-state table under each frame's total. Off by default — the table shows frame totals only.",
    editor_limit_states: "Limit to 5 states per frame",
    editor_limit_states_hint:
      "Shows the top 5 states in each frame; the rest collapse into a “… N more” row with their combined %.",
    editor_title: "Title (optional)",
    editor_title_placeholder: "Defaults to the tracker's name",
  },
  bg: {
    card_description: "Време в състояние и преходи по интервали — ленти, кръгова диаграма или таблица.",
    error_no_tracker_id: "Трябва да зададете 'tracker_id' в конфигурацията на картата.",
    error_unknown_chart: "Непознат тип диаграма '{chart}' (използвайте bars|pie|table).",
    not_configured: "Картата не е конфигурирана.",
    no_sensors: "Не са намерени сензори на Entity State Tracker за този тракер.",
    sensors_unavailable: "Сензорите на този тракер в момента не са налични.",
    no_frames_match: "Няма времеви интервали, отговарящи на зададения филтър.",
    members_heading: "Членове · текущо състояние",
    entity_unavailable: "недостъпен",
    state_unknown: "неизвестно",
    tracking_unavailable: "Проследяване: {name} · недостъпен",
    tracking_now: "Проследяване: {name} · сега {state}",
    since_time: "от {time}",
    changed_min_ago_one: "промяна преди {n} мин",
    changed_min_ago_other: "промяна преди {n} мин",
    changed_h_ago_one: "промяна преди {n} ч",
    changed_h_ago_other: "промяна преди {n} ч",
    changed_d_ago_one: "промяна преди {n} ден",
    changed_d_ago_other: "промяна преди {n} дни",
    data_since: "данни от {date}",
    duration_s: "{n} с",
    duration_min: "{n} мин",
    duration_h: "{n} ч",
    duration_d: "{n} д",
    visits_one: "{count} посещение",
    visits_other: "{count} посещения",
    tooltip_avg: "ср. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "ср. {duration} на посещение",
    tracked_states_group: "проследявани състояния",
    tracked_slice: "проследявано",
    compliance_met: "Съответства · {pct}",
    compliance_unmet: "Не съответства · {pct}",
    compliance_score: "съответствие {pct}",
    tracked_state_line: "Проследявано състояние: {states}",
    tracked_states_line: "Проследявани състояния: {states}",
    compliance_target: "Цел за съответствие ≥ {threshold}%",
    compliance: "Съответствие",
    column_frame: "Интервал",
    column_duration: "Времетраене",
    slice_no_data: "Няма данни",
    slice_untracked: "други",
    more_states_one: "… още {count}",
    more_states_other: "… още {count}",
    editor_tracker: "Тракер",
    editor_tracker_not_found: "{id} (не е намерен)",
    editor_no_trackers: "Няма тракери на Entity State Tracker. Първо добавете такъв от Настройки → Устройства и услуги.",
    editor_tracker_hint: "Изберете тракер за показване — картата открива всичките му интервали автоматично.",
    editor_chart: "Диаграма",
    editor_chart_bars: "Ленти (по един ред на интервал)",
    editor_chart_pie: "Кръгова (по един пръстен на интервал)",
    editor_chart_table: "Таблица (състояния, групирани по интервал)",
    editor_frames: "Времеви интервали",
    editor_frames_hint: "Кои интервали да се показват (кръговата диаграма чертае по един пръстен за всеки). Нищо отметнато = всички интервали.",
    editor_compliance_pie: "Показване на индикатор за съответствие",
    editor_compliance_pie_hint: "Добавя индикатор за оценката на съответствие (зелен при постигната цел, червен при непостигната) до кръговата диаграма на състоянията.",
    editor_group_members: "Показване на членовете на групата",
    editor_group_members_hint: "Проследяваният обект е група — под диаграмата се показват членовете ѝ с текущото им състояние. Показват се само текущи състояния, не проследената история.",
    editor_show_states: "Показване на разбивка по състояния",
    editor_show_states_hint: "Добавя таблица по състояния под общата сума на всеки интервал. Изключено по подразбиране — таблицата показва само общите суми по интервали.",
    editor_limit_states: "Ограничаване до 5 състояния на интервал",
    editor_limit_states_hint: "Показва първите 5 състояния във всеки интервал; останалите се събират в ред „… още N“ с общия си %.",
    editor_title: "Заглавие (незадължително)",
    editor_title_placeholder: "По подразбиране – името на тракера",
  },
  ca: {
    card_description: "Mètriques de temps per estat i de transicions per període — barres, pastís o taula.",
    error_no_tracker_id: "Heu de definir un 'tracker_id' a la configuració de la targeta.",
    error_unknown_chart: "Tipus de gràfic desconegut '{chart}' (useu bars|pie|table).",
    not_configured: "Targeta no configurada.",
    no_sensors: "No s'han trobat sensors d'Entity State Tracker per a aquest seguidor.",
    sensors_unavailable: "Els sensors d'aquest seguidor no estan disponibles ara mateix.",
    no_frames_match: "Cap període coincideix amb el filtre configurat.",
    members_heading: "Membres · estat actual",
    entity_unavailable: "no disponible",
    state_unknown: "desconegut",
    tracking_unavailable: "Seguint: {name} · no disponible",
    tracking_now: "Seguint: {name} · ara {state}",
    since_time: "des de les {time}",
    changed_min_ago_one: "canviat fa {n} min",
    changed_min_ago_many: "canviat fa {n} min",
    changed_min_ago_other: "canviat fa {n} min",
    changed_h_ago_one: "canviat fa {n} h",
    changed_h_ago_many: "canviat fa {n} h",
    changed_h_ago_other: "canviat fa {n} h",
    changed_d_ago_one: "canviat fa {n} d",
    changed_d_ago_many: "canviat fa {n} d",
    changed_d_ago_other: "canviat fa {n} d",
    data_since: "des de {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} visita",
    visits_many: "{count} visites",
    visits_other: "{count} visites",
    tooltip_avg: "mitjana de {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "mitjana de {duration} per visita",
    tracked_states_group: "estats seguits",
    tracked_slice: "seguit",
    compliance_met: "Conforme · {pct}",
    compliance_unmet: "No conforme · {pct}",
    compliance_score: "compliment {pct}",
    tracked_state_line: "Estat seguit: {states}",
    tracked_states_line: "Estats seguits: {states}",
    compliance_target: "Objectiu de compliment ≥ {threshold}%",
    compliance: "Compliment",
    column_frame: "Període",
    column_duration: "Durada",
    slice_no_data: "Sense dades",
    slice_untracked: "altres",
    more_states_one: "… {count} més",
    more_states_many: "… {count} més",
    more_states_other: "… {count} més",
    editor_tracker: "Seguidor",
    editor_tracker_not_found: "{id} (no trobat)",
    editor_no_trackers: "No s'ha trobat cap seguidor d'Entity State Tracker. Primer afegiu-ne un a Configuració → Dispositius i serveis.",
    editor_tracker_hint: "Trieu el seguidor a mostrar — la targeta en troba tots els períodes automàticament.",
    editor_chart: "Gràfic",
    editor_chart_bars: "Barres (una fila per període)",
    editor_chart_pie: "Pastís (un anell per període)",
    editor_chart_table: "Taula (estats agrupats per període)",
    editor_frames: "Períodes",
    editor_frames_hint: "Quins períodes mostrar (el pastís en dibuixa un anell per a cadascun). Sense cap marcat = tots els períodes.",
    editor_compliance_pie: "Mostra l'indicador de compliment",
    editor_compliance_pie_hint: "Afegeix un indicador de la puntuació de compliment (verd si s'assoleix l'objectiu, vermell si no) al costat del pastís d'estats.",
    editor_group_members: "Mostra els membres del grup",
    editor_group_members_hint: "L'entitat seguida és un grup — mostra'n els membres amb el seu estat actual sota el gràfic. Només mostra estats actuals, no l'historial seguit.",
    editor_show_states: "Mostra el desglossament per estat",
    editor_show_states_hint: "Afegeix una taula per estat sota el total de cada període. Desactivat per defecte — la taula només mostra els totals dels períodes.",
    editor_limit_states: "Limita a 5 estats per període",
    editor_limit_states_hint: "Mostra els 5 estats principals de cada període; la resta s'agrupen en una fila «… N més» amb el seu % combinat.",
    editor_title: "Títol (opcional)",
    editor_title_placeholder: "Per defecte, el nom del seguidor",
  },
  cs: {
    card_description: "Doba ve stavech a přechody podle období — pruhy, koláč nebo tabulka.",
    error_no_tracker_id: "V konfiguraci karty musíte zadat 'tracker_id'.",
    error_unknown_chart: "Neznámý typ grafu '{chart}' (použijte bars|pie|table).",
    not_configured: "Karta není nakonfigurována.",
    no_sensors: "Pro tento sledovač nebyly nalezeny žádné senzory Entity State Tracker.",
    sensors_unavailable: "Senzory tohoto sledovače jsou momentálně nedostupné.",
    no_frames_match: "Nastavenému filtru neodpovídá žádné období.",
    members_heading: "Členové · aktuální stav",
    entity_unavailable: "nedostupné",
    state_unknown: "neznámé",
    tracking_unavailable: "Sledování: {name} · nedostupné",
    tracking_now: "Sledování: {name} · nyní {state}",
    since_time: "od {time}",
    changed_min_ago_one: "změna před {n} min",
    changed_min_ago_few: "změna před {n} min",
    changed_min_ago_many: "změna před {n} min",
    changed_min_ago_other: "změna před {n} min",
    changed_h_ago_one: "změna před {n} h",
    changed_h_ago_few: "změna před {n} h",
    changed_h_ago_many: "změna před {n} h",
    changed_h_ago_other: "změna před {n} h",
    changed_d_ago_one: "změna před {n} d",
    changed_d_ago_few: "změna před {n} d",
    changed_d_ago_many: "změna před {n} d",
    changed_d_ago_other: "změna před {n} d",
    data_since: "data od {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} návštěva",
    visits_few: "{count} návštěvy",
    visits_many: "{count} návštěvy",
    visits_other: "{count} návštěv",
    tooltip_avg: "prům. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "prům. {duration} na návštěvu",
    tracked_states_group: "sledované stavy",
    tracked_slice: "sledováno",
    compliance_met: "Ve shodě · {pct}",
    compliance_unmet: "Mimo shodu · {pct}",
    compliance_score: "shoda {pct}",
    tracked_state_line: "Sledovaný stav: {states}",
    tracked_states_line: "Sledované stavy: {states}",
    compliance_target: "Cíl shody ≥ {threshold}%",
    compliance: "Shoda",
    column_frame: "Období",
    column_duration: "Trvání",
    slice_no_data: "Žádná data",
    slice_untracked: "ostatní",
    more_states_one: "… {count} další",
    more_states_few: "… {count} další",
    more_states_many: "… {count} dalšího",
    more_states_other: "… {count} dalších",
    editor_tracker: "Sledovač",
    editor_tracker_not_found: "{id} (nenalezeno)",
    editor_no_trackers: "Nebyly nalezeny žádné sledovače Entity State Tracker. Nejprve nějaký přidejte v Nastavení → Zařízení a služby.",
    editor_tracker_hint: "Vyberte sledovač k zobrazení — karta sama najde všechna jeho období.",
    editor_chart: "Graf",
    editor_chart_bars: "Pruhy (jeden řádek na období)",
    editor_chart_pie: "Koláč (jeden prstenec na období)",
    editor_chart_table: "Tabulka (stavy seskupené podle období)",
    editor_frames: "Období",
    editor_frames_hint: "Která období zobrazit (koláč vykreslí pro každé jeden prstenec). Nic nezaškrtnuto = všechna období.",
    editor_compliance_pie: "Zobrazit ukazatel shody",
    editor_compliance_pie_hint: "Vedle koláče stavů přidá ukazatel skóre shody (zelený při splnění cíle, jinak červený).",
    editor_group_members: "Zobrazit členy skupiny",
    editor_group_members_hint: "Sledovaná entita je skupina — pod grafem vypíše její členy s jejich aktuálním stavem. Zobrazuje pouze aktuální stavy, ne sledovanou historii.",
    editor_show_states: "Zobrazit rozpad podle stavů",
    editor_show_states_hint: "Pod součtem každého období přidá tabulku podle stavů. Ve výchozím nastavení vypnuto — tabulka zobrazuje jen součty období.",
    editor_limit_states: "Omezit na 5 stavů na období",
    editor_limit_states_hint: "Zobrazí 5 nejčastějších stavů v každém období; ostatní se sloučí do řádku „… N dalších“ s jejich souhrnným %.",
    editor_title: "Název (volitelné)",
    editor_title_placeholder: "Výchozí je název sledovače",
  },
  da: {
    card_description: "Tid i tilstand og overgangsmålinger pr. tidsrum — søjler, cirkel eller tabel.",
    error_no_tracker_id: "Du skal angive et 'tracker_id' i kortets konfiguration.",
    error_unknown_chart: "Ukendt diagramtype '{chart}' (brug bars|pie|table).",
    not_configured: "Kortet er ikke konfigureret.",
    no_sensors: "Ingen Entity State Tracker-sensorer fundet for denne tracker.",
    sensors_unavailable: "Denne trackers sensorer er ikke tilgængelige lige nu.",
    no_frames_match: "Ingen tidsrum matcher det konfigurerede filter.",
    members_heading: "Medlemmer · live-tilstand",
    entity_unavailable: "utilgængelig",
    state_unknown: "ukendt",
    tracking_unavailable: "Sporer: {name} · utilgængelig",
    tracking_now: "Sporer: {name} · nu {state}",
    since_time: "siden {time}",
    changed_min_ago_one: "ændret for {n} min. siden",
    changed_min_ago_other: "ændret for {n} min. siden",
    changed_h_ago_one: "ændret for {n} time siden",
    changed_h_ago_other: "ændret for {n} timer siden",
    changed_d_ago_one: "ændret for {n} dag siden",
    changed_d_ago_other: "ændret for {n} dage siden",
    data_since: "siden {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} t",
    duration_d: "{n} d",
    visits_one: "{count} besøg",
    visits_other: "{count} besøg",
    tooltip_avg: "gns. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "gns. {duration} pr. besøg",
    tracked_states_group: "sporede tilstande",
    tracked_slice: "sporet",
    compliance_met: "Overholdende · {pct}",
    compliance_unmet: "Ikke overholdende · {pct}",
    compliance_score: "overholdelse {pct}",
    tracked_state_line: "Sporet tilstand: {states}",
    tracked_states_line: "Sporede tilstande: {states}",
    compliance_target: "Overholdelsesmål ≥ {threshold}%",
    compliance: "Overholdelse",
    column_frame: "Tidsrum",
    column_duration: "Varighed",
    slice_no_data: "Ingen data",
    slice_untracked: "andet",
    more_states_one: "… {count} mere",
    more_states_other: "… {count} flere",
    editor_tracker: "Tracker",
    editor_tracker_not_found: "{id} (ikke fundet)",
    editor_no_trackers: "Ingen Entity State Tracker-trackere fundet. Tilføj først en via Indstillinger → Enheder og tjenester.",
    editor_tracker_hint: "Vælg den tracker, der skal vises — kortet finder automatisk alle dens tidsrum.",
    editor_chart: "Diagram",
    editor_chart_bars: "Søjler (én række pr. tidsrum)",
    editor_chart_pie: "Cirkel (en donut pr. tidsrum)",
    editor_chart_table: "Tabel (tilstande grupperet efter tidsrum)",
    editor_frames: "Tidsrum",
    editor_frames_hint: "Hvilke tidsrum der vises (cirkel tegner en donut for hvert). Intet valgt = alle tidsrum.",
    editor_compliance_pie: "Vis overholdelsesmåler",
    editor_compliance_pie_hint: "Tilføjer en måler for overholdelsesscoren (grøn, når målet er nået, rød, når det ikke er nået) ved siden af tilstandscirklen.",
    editor_group_members: "Vis gruppemedlemmer",
    editor_group_members_hint: "Den sporede entitet er en gruppe — vis dens medlemmer med deres aktuelle live-tilstand under diagrammet. Viser kun live-tilstande, ikke sporet historik.",
    editor_show_states: "Vis opdeling pr. tilstand",
    editor_show_states_hint: "Tilføjer en opdeling pr. tilstand under hvert tidsrums total. Slået fra som standard — tabellen viser kun totaler pr. tidsrum.",
    editor_limit_states: "Begræns til 5 tilstande pr. tidsrum",
    editor_limit_states_hint: "Viser de 5 største tilstande i hvert tidsrum; resten samles i en „… N flere“-række med deres samlede %.",
    editor_title: "Titel (valgfri)",
    editor_title_placeholder: "Bruger som standard trackerens navn",
  },
  de: {
    card_description: "Zustandsdauer und Zustandswechsel pro Zeitraum – Balken, Kreis oder Tabelle.",
    error_no_tracker_id: "In der Kartenkonfiguration muss eine 'tracker_id' angegeben werden.",
    error_unknown_chart: "Unbekannter Diagrammtyp '{chart}' (verwende bars|pie|table).",
    not_configured: "Karte nicht konfiguriert.",
    no_sensors: "Keine Sensoren von Entity State Tracker für diesen Tracker gefunden.",
    sensors_unavailable: "Die Sensoren dieses Trackers sind gerade nicht verfügbar.",
    no_frames_match: "Kein Zeitraum entspricht dem konfigurierten Filter.",
    members_heading: "Mitglieder · Live-Zustand",
    entity_unavailable: "nicht verfügbar",
    state_unknown: "unbekannt",
    tracking_unavailable: "Verfolgt: {name} · nicht verfügbar",
    tracking_now: "Verfolgt: {name} · jetzt {state}",
    since_time: "seit {time}",
    changed_min_ago_one: "vor {n} Min. geändert",
    changed_min_ago_other: "vor {n} Min. geändert",
    changed_h_ago_one: "vor {n} Std. geändert",
    changed_h_ago_other: "vor {n} Std. geändert",
    changed_d_ago_one: "vor {n} Tag geändert",
    changed_d_ago_other: "vor {n} Tagen geändert",
    data_since: "seit {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} T",
    visits_one: "{count} Aufenthalt",
    visits_other: "{count} Aufenthalte",
    tooltip_avg: "Ø {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "Ø {duration} pro Aufenthalt",
    tracked_states_group: "verfolgte Zustände",
    tracked_slice: "verfolgt",
    compliance_met: "Konform · {pct}",
    compliance_unmet: "Nicht konform · {pct}",
    compliance_score: "Konformität {pct}",
    tracked_state_line: "Verfolgter Zustand: {states}",
    tracked_states_line: "Verfolgte Zustände: {states}",
    compliance_target: "Konformitätsziel ≥ {threshold}%",
    compliance: "Konformität",
    column_frame: "Zeitraum",
    column_duration: "Dauer",
    slice_no_data: "Keine Daten",
    slice_untracked: "sonstige",
    more_states_one: "… {count} weiterer",
    more_states_other: "… {count} weitere",
    editor_tracker: "Tracker",
    editor_tracker_not_found: "{id} (nicht gefunden)",
    editor_no_trackers: "Keine Tracker von Entity State Tracker gefunden. Füge zuerst einen über Einstellungen → Geräte & Dienste hinzu.",
    editor_tracker_hint: "Wähle den anzuzeigenden Tracker – die Karte findet alle seine Zeiträume automatisch.",
    editor_chart: "Diagramm",
    editor_chart_bars: "Balken (eine Zeile pro Zeitraum)",
    editor_chart_pie: "Kreis (ein Ring pro Zeitraum)",
    editor_chart_table: "Tabelle (Zustände nach Zeitraum gruppiert)",
    editor_frames: "Zeiträume",
    editor_frames_hint: "Welche Zeiträume angezeigt werden (Kreis zeichnet je einen Ring). Keiner ausgewählt = alle Zeiträume.",
    editor_compliance_pie: "Konformitätsanzeige einblenden",
    editor_compliance_pie_hint: "Fügt neben dem Zustandskreis eine Anzeige der Konformitätsbewertung hinzu (grün bei erreichtem Ziel, sonst rot).",
    editor_group_members: "Gruppenmitglieder anzeigen",
    editor_group_members_hint: "Die verfolgte Entität ist eine Gruppe – listet ihre Mitglieder mit ihrem aktuellen Live-Zustand unter dem Diagramm auf. Zeigt nur Live-Zustände, nicht den verfolgten Verlauf.",
    editor_show_states: "Aufschlüsselung pro Zustand anzeigen",
    editor_show_states_hint: "Fügt unter der Summe jedes Zeitraums eine Tabelle pro Zustand hinzu. Standardmäßig aus – die Tabelle zeigt nur die Summen der Zeiträume.",
    editor_limit_states: "Auf 5 Zustände pro Zeitraum begrenzen",
    editor_limit_states_hint: "Zeigt in jedem Zeitraum die 5 Zustände mit dem größten Anteil; der Rest wird in einer Zeile „… N weitere“ mit ihrem Gesamtanteil in % zusammengefasst.",
    editor_title: "Titel (optional)",
    editor_title_placeholder: "Standardmäßig der Name des Trackers",
  },
  el: {
    card_description: "Μετρήσεις χρόνου ανά κατάσταση και μεταβάσεων ανά πλαίσιο — μπάρες, πίτα ή πίνακας.",
    error_no_tracker_id: "Πρέπει να ορίσετε ένα 'tracker_id' στη διαμόρφωση της κάρτας.",
    error_unknown_chart: "Άγνωστος τύπος γραφήματος '{chart}' (χρησιμοποιήστε bars|pie|table).",
    not_configured: "Η κάρτα δεν έχει διαμορφωθεί.",
    no_sensors: "Δεν βρέθηκαν αισθητήρες Entity State Tracker για αυτήν την παρακολούθηση.",
    sensors_unavailable: "Οι αισθητήρες αυτής της παρακολούθησης δεν είναι διαθέσιμοι αυτή τη στιγμή.",
    no_frames_match: "Κανένα χρονικό πλαίσιο δεν ταιριάζει με το φίλτρο που έχει οριστεί.",
    members_heading: "Μέλη · τρέχουσα κατάσταση",
    entity_unavailable: "μη διαθέσιμο",
    state_unknown: "άγνωστο",
    tracking_unavailable: "Παρακολούθηση: {name} · μη διαθέσιμο",
    tracking_now: "Παρακολούθηση: {name} · τώρα {state}",
    since_time: "από τις {time}",
    changed_min_ago_one: "άλλαξε πριν από {n} λεπτό",
    changed_min_ago_other: "άλλαξε πριν από {n} λεπτά",
    changed_h_ago_one: "άλλαξε πριν από {n} ώρα",
    changed_h_ago_other: "άλλαξε πριν από {n} ώρες",
    changed_d_ago_one: "άλλαξε πριν από {n} ημέρα",
    changed_d_ago_other: "άλλαξε πριν από {n} ημέρες",
    data_since: "δεδομένα από {date}",
    duration_s: "{n} δευτ.",
    duration_min: "{n} λεπ.",
    duration_h: "{n} ώ.",
    duration_d: "{n} ημ.",
    visits_one: "{count} επίσκεψη",
    visits_other: "{count} επισκέψεις",
    tooltip_avg: "μ.ό. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "μ.ό. {duration} ανά επίσκεψη",
    tracked_states_group: "παρακολουθούμενες καταστάσεις",
    tracked_slice: "παρακολουθούμενο",
    compliance_met: "Συμμορφούμενο · {pct}",
    compliance_unmet: "Μη συμμορφούμενο · {pct}",
    compliance_score: "συμμόρφωση {pct}",
    tracked_state_line: "Παρακολουθούμενη κατάσταση: {states}",
    tracked_states_line: "Παρακολουθούμενες καταστάσεις: {states}",
    compliance_target: "Στόχος συμμόρφωσης ≥ {threshold}%",
    compliance: "Συμμόρφωση",
    column_frame: "Πλαίσιο",
    column_duration: "Διάρκεια",
    slice_no_data: "Χωρίς δεδομένα",
    slice_untracked: "άλλο",
    more_states_one: "… {count} ακόμη",
    more_states_other: "… {count} ακόμη",
    editor_tracker: "Παρακολούθηση",
    editor_tracker_not_found: "{id} (δεν βρέθηκε)",
    editor_no_trackers: "Δεν βρέθηκαν παρακολουθήσεις Entity State Tracker. Προσθέστε πρώτα μία από τις Ρυθμίσεις → Συσκευές & υπηρεσίες.",
    editor_tracker_hint: "Επιλέξτε την παρακολούθηση προς εμφάνιση — η κάρτα βρίσκει αυτόματα όλα τα πλαίσιά της.",
    editor_chart: "Γράφημα",
    editor_chart_bars: "Μπάρες (μία γραμμή ανά πλαίσιο)",
    editor_chart_pie: "Πίτα (ένας δακτύλιος ανά πλαίσιο)",
    editor_chart_table: "Πίνακας (καταστάσεις ομαδοποιημένες ανά πλαίσιο)",
    editor_frames: "Χρονικά πλαίσια",
    editor_frames_hint: "Ποια πλαίσια θα εμφανίζονται (η πίτα σχεδιάζει έναν δακτύλιο για το καθένα). Κανένα επιλεγμένο = όλα τα πλαίσια.",
    editor_compliance_pie: "Εμφάνιση μετρητή συμμόρφωσης",
    editor_compliance_pie_hint: "Προσθέτει έναν μετρητή βαθμολογίας συμμόρφωσης (πράσινος όταν επιτυγχάνεται ο στόχος, κόκκινος όταν όχι) δίπλα στην πίτα καταστάσεων.",
    editor_group_members: "Εμφάνιση μελών ομάδας",
    editor_group_members_hint: "Η παρακολουθούμενη οντότητα είναι ομάδα — εμφανίζονται τα μέλη της με την τρέχουσα κατάστασή τους κάτω από το γράφημα. Δείχνει μόνο τρέχουσες καταστάσεις, όχι το παρακολουθούμενο ιστορικό.",
    editor_show_states: "Εμφάνιση ανάλυσης ανά κατάσταση",
    editor_show_states_hint: "Προσθέτει πίνακα ανά κατάσταση κάτω από το σύνολο κάθε πλαισίου. Απενεργοποιημένο από προεπιλογή — ο πίνακας δείχνει μόνο τα σύνολα των πλαισίων.",
    editor_limit_states: "Όριο 5 καταστάσεων ανά πλαίσιο",
    editor_limit_states_hint: "Εμφανίζει τις 5 κορυφαίες καταστάσεις σε κάθε πλαίσιο· οι υπόλοιπες συγχωνεύονται σε μια γραμμή «… N ακόμη» με το συνολικό τους %.",
    editor_title: "Τίτλος (προαιρετικό)",
    editor_title_placeholder: "Προεπιλογή: το όνομα της παρακολούθησης",
  },
  es: {
    card_description: "Tiempo en cada estado y transiciones por periodo — barras, gráfico circular o tabla.",
    error_no_tracker_id: "Debes definir un 'tracker_id' en la configuración de la tarjeta.",
    error_unknown_chart: "Tipo de gráfico desconocido '{chart}' (usa bars|pie|table).",
    not_configured: "Tarjeta sin configurar.",
    no_sensors: "No se encontraron sensores de Entity State Tracker para este rastreador.",
    sensors_unavailable: "Los sensores de este rastreador no están disponibles en este momento.",
    no_frames_match: "Ningún periodo coincide con el filtro configurado.",
    members_heading: "Miembros · estado en vivo",
    entity_unavailable: "no disponible",
    state_unknown: "desconocido",
    tracking_unavailable: "Rastreando: {name} · no disponible",
    tracking_now: "Rastreando: {name} · ahora {state}",
    since_time: "desde {time}",
    changed_min_ago_one: "cambió hace {n} min",
    changed_min_ago_many: "cambió hace {n} min",
    changed_min_ago_other: "cambió hace {n} min",
    changed_h_ago_one: "cambió hace {n} h",
    changed_h_ago_many: "cambió hace {n} h",
    changed_h_ago_other: "cambió hace {n} h",
    changed_d_ago_one: "cambió hace {n} d",
    changed_d_ago_many: "cambió hace {n} d",
    changed_d_ago_other: "cambió hace {n} d",
    data_since: "desde {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} visita",
    visits_many: "{count} visitas",
    visits_other: "{count} visitas",
    tooltip_avg: "media {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "media de {duration} por visita",
    tracked_states_group: "estados rastreados",
    tracked_slice: "rastreado",
    compliance_met: "Conforme · {pct}",
    compliance_unmet: "No conforme · {pct}",
    compliance_score: "cumplimiento {pct}",
    tracked_state_line: "Estado rastreado: {states}",
    tracked_states_line: "Estados rastreados: {states}",
    compliance_target: "Objetivo de cumplimiento ≥ {threshold}%",
    compliance: "Cumplimiento",
    column_frame: "Periodo",
    column_duration: "Duración",
    slice_no_data: "Sin datos",
    slice_untracked: "otros",
    more_states_one: "… {count} más",
    more_states_many: "… {count} más",
    more_states_other: "… {count} más",
    editor_tracker: "Rastreador",
    editor_tracker_not_found: "{id} (no encontrado)",
    editor_no_trackers: "No se encontraron rastreadores de Entity State Tracker. Añade uno primero en Ajustes → Dispositivos y servicios.",
    editor_tracker_hint: "Elige el rastreador que se mostrará; la tarjeta encuentra todos sus periodos automáticamente.",
    editor_chart: "Gráfico",
    editor_chart_bars: "Barras (una fila por periodo)",
    editor_chart_pie: "Circular (un anillo por periodo)",
    editor_chart_table: "Tabla (estados agrupados por periodo)",
    editor_frames: "Periodos",
    editor_frames_hint: "Qué periodos mostrar (el gráfico circular dibuja un anillo por cada uno). Si no marcas ninguno, se muestran todos.",
    editor_compliance_pie: "Mostrar indicador de cumplimiento",
    editor_compliance_pie_hint: "Añade un indicador de la puntuación de cumplimiento (verde si se alcanza el objetivo, rojo si no) junto al gráfico circular de estados.",
    editor_group_members: "Mostrar miembros del grupo",
    editor_group_members_hint: "La entidad rastreada es un grupo: muestra sus miembros con su estado actual en vivo debajo del gráfico. Solo muestra estados en vivo, no el historial rastreado.",
    editor_show_states: "Mostrar desglose por estado",
    editor_show_states_hint: "Añade una tabla desglosada por estado bajo el total de cada periodo. Desactivado por defecto: la tabla muestra solo los totales de cada periodo.",
    editor_limit_states: "Limitar a 5 estados por periodo",
    editor_limit_states_hint: "Muestra los 5 estados principales de cada periodo; el resto se agrupa en una fila «… N más» con su % combinado.",
    editor_title: "Título (opcional)",
    editor_title_placeholder: "Por defecto, el nombre del rastreador",
  },
  fi: {
    card_description: "Tilojen kestot ja siirtymät aikajaksoittain — palkit, piirakka tai taulukko.",
    error_no_tracker_id: "Kortin määrityksessä on oltava 'tracker_id'.",
    error_unknown_chart: "Tuntematon kaaviotyyppi '{chart}' (käytä bars|pie|table).",
    not_configured: "Korttia ei ole määritetty.",
    no_sensors: "Tälle seuraajalle ei löytynyt Entity State Tracker -antureita.",
    sensors_unavailable: "Tämän seuraajan anturit eivät ole juuri nyt käytettävissä.",
    no_frames_match: "Mikään aikajakso ei vastaa määritettyä suodatinta.",
    members_heading: "Jäsenet · nykytila",
    entity_unavailable: "ei käytettävissä",
    state_unknown: "tuntematon",
    tracking_unavailable: "Seurataan: {name} · ei käytettävissä",
    tracking_now: "Seurataan: {name} · nyt {state}",
    since_time: "klo {time} alkaen",
    changed_min_ago_one: "muuttui {n} min sitten",
    changed_min_ago_other: "muuttui {n} min sitten",
    changed_h_ago_one: "muuttui {n} h sitten",
    changed_h_ago_other: "muuttui {n} h sitten",
    changed_d_ago_one: "muuttui {n} pv sitten",
    changed_d_ago_other: "muuttui {n} pv sitten",
    data_since: "tiedot {date} alkaen",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} pv",
    visits_one: "{count} käynti",
    visits_other: "{count} käyntiä",
    tooltip_avg: "keskim. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "keskim. {duration} käyntiä kohden",
    tracked_states_group: "seuratut tilat",
    tracked_slice: "seurattu",
    compliance_met: "Vaatimusten mukainen · {pct}",
    compliance_unmet: "Ei vaatimusten mukainen · {pct}",
    compliance_score: "vaatimustenmukaisuus {pct}",
    tracked_state_line: "Seurattu tila: {states}",
    tracked_states_line: "Seuratut tilat: {states}",
    compliance_target: "Vaatimustenmukaisuuden tavoite ≥ {threshold}%",
    compliance: "Vaatimustenmukaisuus",
    column_frame: "Jakso",
    column_duration: "Kesto",
    slice_no_data: "Ei tietoja",
    slice_untracked: "muut",
    more_states_one: "… {count} muu",
    more_states_other: "… {count} muuta",
    editor_tracker: "Seuraaja",
    editor_tracker_not_found: "{id} (ei löydy)",
    editor_no_trackers: "Entity State Tracker -seuraajia ei löytynyt. Lisää ensin seuraaja kohdassa Asetukset → Laitteet ja palvelut.",
    editor_tracker_hint: "Valitse näytettävä seuraaja — kortti löytää kaikki sen aikajaksot automaattisesti.",
    editor_chart: "Kaavio",
    editor_chart_bars: "Palkit (yksi rivi aikajaksoa kohden)",
    editor_chart_pie: "Piirakka (rengas kullekin aikajaksolle)",
    editor_chart_table: "Taulukko (tilat aikajaksoittain)",
    editor_frames: "Aikajaksot",
    editor_frames_hint: "Näytettävät aikajaksot (piirakka piirtää kullekin oman renkaan). Jos mitään ei ole valittu, näytetään kaikki.",
    editor_compliance_pie: "Näytä vaatimustenmukaisuusmittari",
    editor_compliance_pie_hint: "Lisää tilapiirakan viereen vaatimustenmukaisuusmittarin (vihreä, kun tavoite täyttyy, punainen, kun ei).",
    editor_group_members: "Näytä ryhmän jäsenet",
    editor_group_members_hint: "Seurattu entiteetti on ryhmä — luettelee sen jäsenet ja niiden nykyisen tilan kaavion alla. Näyttää vain nykytilat, ei seurattua historiaa.",
    editor_show_states: "Näytä erittely tiloittain",
    editor_show_states_hint: "Lisää tilakohtaisen taulukon kunkin aikajakson kokonaisajan alle. Oletuksena pois päältä — taulukko näyttää vain aikajaksojen kokonaisajat.",
    editor_limit_states: "Rajoita 5 tilaan aikajaksoa kohden",
    editor_limit_states_hint: "Näyttää kunkin aikajakson 5 suurinta tilaa; loput yhdistetään ”… N muuta” -riville, jossa näkyy niiden yhteenlaskettu prosenttiosuus.",
    editor_title: "Otsikko (valinnainen)",
    editor_title_placeholder: "Oletuksena seuraajan nimi",
  },
  fr: {
    card_description: "Durée par état et métriques de transition par période — barres, secteurs ou tableau.",
    error_no_tracker_id: "Vous devez définir un 'tracker_id' dans la configuration de la carte.",
    error_unknown_chart: "Type de graphique inconnu '{chart}' (utilisez bars|pie|table).",
    not_configured: "Carte non configurée.",
    no_sensors: "Aucun capteur Entity State Tracker trouvé pour ce suivi.",
    sensors_unavailable: "Les capteurs de ce suivi sont indisponibles pour le moment.",
    no_frames_match: "Aucune période ne correspond au filtre configuré.",
    members_heading: "Membres · état en direct",
    entity_unavailable: "indisponible",
    state_unknown: "inconnu",
    tracking_unavailable: "Suivi : {name} · indisponible",
    tracking_now: "Suivi : {name} · actuellement {state}",
    since_time: "depuis {time}",
    changed_min_ago_one: "changé il y a {n} min",
    changed_min_ago_many: "changé il y a {n} min",
    changed_min_ago_other: "changé il y a {n} min",
    changed_h_ago_one: "changé il y a {n} h",
    changed_h_ago_many: "changé il y a {n} h",
    changed_h_ago_other: "changé il y a {n} h",
    changed_d_ago_one: "changé il y a {n} j",
    changed_d_ago_many: "changé il y a {n} j",
    changed_d_ago_other: "changé il y a {n} j",
    data_since: "depuis le {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} j",
    visits_one: "{count} visite",
    visits_many: "{count} visites",
    visits_other: "{count} visites",
    tooltip_avg: "moy. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "moy. {duration} par visite",
    tracked_states_group: "états suivis",
    tracked_slice: "suivi",
    compliance_met: "Conforme · {pct}",
    compliance_unmet: "Non conforme · {pct}",
    compliance_score: "conformité {pct}",
    tracked_state_line: "État suivi : {states}",
    tracked_states_line: "États suivis : {states}",
    compliance_target: "Objectif de conformité ≥ {threshold}%",
    compliance: "Conformité",
    column_frame: "Période",
    column_duration: "Durée",
    slice_no_data: "Aucune donnée",
    slice_untracked: "autre",
    more_states_one: "… {count} autre",
    more_states_many: "… {count} autres",
    more_states_other: "… {count} autres",
    editor_tracker: "Suivi",
    editor_tracker_not_found: "{id} (introuvable)",
    editor_no_trackers: "Aucun suivi Entity State Tracker trouvé. Ajoutez-en d'abord un via Paramètres → Appareils et services.",
    editor_tracker_hint: "Choisissez le suivi à afficher — la carte détecte automatiquement toutes ses périodes.",
    editor_chart: "Graphique",
    editor_chart_bars: "Barres (une ligne par période)",
    editor_chart_pie: "Secteurs (un anneau par période)",
    editor_chart_table: "Tableau (états regroupés par période)",
    editor_frames: "Périodes",
    editor_frames_hint: "Périodes à afficher (le graphique en secteurs trace un anneau pour chacune). Aucune cochée = toutes les périodes.",
    editor_compliance_pie: "Afficher la jauge de conformité",
    editor_compliance_pie_hint: "Ajoute une jauge du score de conformité (verte si l'objectif est atteint, rouge sinon) à côté du graphique en secteurs des états.",
    editor_group_members: "Afficher les membres du groupe",
    editor_group_members_hint: "L'entité suivie est un groupe — liste ses membres avec leur état actuel en direct sous le graphique. N'affiche que les états en direct, pas l'historique suivi.",
    editor_show_states: "Afficher la répartition par état",
    editor_show_states_hint: "Ajoute un tableau par état sous le total de chaque période. Désactivé par défaut — le tableau n'affiche alors que les totaux des périodes.",
    editor_limit_states: "Limiter à 5 états par période",
    editor_limit_states_hint: "Affiche les 5 principaux états de chaque période ; les autres sont regroupés dans une ligne « … N autres » avec leur % cumulé.",
    editor_title: "Titre (facultatif)",
    editor_title_placeholder: "Par défaut, le nom du suivi",
  },
  hr: {
    card_description: "Vrijeme u stanju i prijelazi po razdoblju — trake, tortni grafikon ili tablica.",
    error_no_tracker_id: "U konfiguraciji kartice morate definirati 'tracker_id'.",
    error_unknown_chart: "Nepoznata vrsta grafikona '{chart}' (koristite bars|pie|table).",
    not_configured: "Kartica nije konfigurirana.",
    no_sensors: "Za ovog pratitelja nisu pronađeni senzori Entity State Trackera.",
    sensors_unavailable: "Senzori ovog pratitelja trenutačno nisu dostupni.",
    no_frames_match: "Nijedno vremensko razdoblje ne odgovara postavljenom filtru.",
    members_heading: "Članovi · trenutačno stanje",
    entity_unavailable: "nedostupno",
    state_unknown: "nepoznato",
    tracking_unavailable: "Praćenje: {name} · nedostupno",
    tracking_now: "Praćenje: {name} · sada {state}",
    since_time: "od {time}",
    changed_min_ago_one: "promjena prije {n} min",
    changed_min_ago_few: "promjena prije {n} min",
    changed_min_ago_other: "promjena prije {n} min",
    changed_h_ago_one: "promjena prije {n} h",
    changed_h_ago_few: "promjena prije {n} h",
    changed_h_ago_other: "promjena prije {n} h",
    changed_d_ago_one: "promjena prije {n} d",
    changed_d_ago_few: "promjena prije {n} d",
    changed_d_ago_other: "promjena prije {n} d",
    data_since: "podaci od {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} posjet",
    visits_few: "{count} posjeta",
    visits_other: "{count} posjeta",
    tooltip_avg: "prosj. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "prosj. {duration} po posjetu",
    tracked_states_group: "praćena stanja",
    tracked_slice: "praćeno",
    compliance_met: "Usklađeno · {pct}",
    compliance_unmet: "Neusklađeno · {pct}",
    compliance_score: "usklađenost {pct}",
    tracked_state_line: "Praćeno stanje: {states}",
    tracked_states_line: "Praćena stanja: {states}",
    compliance_target: "Cilj usklađenosti ≥ {threshold}%",
    compliance: "Usklađenost",
    column_frame: "Razdoblje",
    column_duration: "Trajanje",
    slice_no_data: "Nema podataka",
    slice_untracked: "ostalo",
    more_states_one: "… još {count}",
    more_states_few: "… još {count}",
    more_states_other: "… još {count}",
    editor_tracker: "Pratitelj",
    editor_tracker_not_found: "{id} (nije pronađen)",
    editor_no_trackers: "Nisu pronađeni pratitelji Entity State Trackera. Najprije dodaj pratitelja putem Postavke → Uređaji i usluge.",
    editor_tracker_hint: "Odaberi pratitelja za prikaz — kartica automatski pronalazi sva njegova razdoblja.",
    editor_chart: "Grafikon",
    editor_chart_bars: "Trake (jedan redak po razdoblju)",
    editor_chart_pie: "Tortni (jedan prsten po razdoblju)",
    editor_chart_table: "Tablica (stanja grupirana po razdoblju)",
    editor_frames: "Vremenska razdoblja",
    editor_frames_hint: "Koja razdoblja prikazati (tortni grafikon crta po jedan prsten za svako). Ništa označeno = sva razdoblja.",
    editor_compliance_pie: "Prikaži mjerač usklađenosti",
    editor_compliance_pie_hint: "Dodaje mjerač rezultata usklađenosti (zelen kad je cilj postignut, crven kad nije) uz tortni grafikon stanja.",
    editor_group_members: "Prikaži članove grupe",
    editor_group_members_hint: "Praćeni entitet je grupa — ispod grafikona prikaži njezine članove s trenutačnim stanjem uživo. Prikazuje samo trenutačna stanja, ne praćenu povijest.",
    editor_show_states: "Prikaži raščlambu po stanju",
    editor_show_states_hint: "Dodaje tablicu po stanjima ispod ukupnog zbroja svakog razdoblja. Prema zadanim postavkama isključeno — tablica prikazuje samo ukupne zbrojeve razdoblja.",
    editor_limit_states: "Ograniči na 5 stanja po razdoblju",
    editor_limit_states_hint: "Prikazuje 5 najzastupljenijih stanja u svakom razdoblju; ostala se sažimaju u redak „… još N” s njihovim ukupnim %.",
    editor_title: "Naslov (neobavezno)",
    editor_title_placeholder: "Zadano: naziv pratitelja",
  },
  hu: {
    card_description: "Állapotidő- és váltásmutatók időszakonként — sávok, kördiagram vagy táblázat.",
    error_no_tracker_id: "A kártya konfigurációjában meg kell adni a 'tracker_id' értéket.",
    error_unknown_chart: "Ismeretlen diagramtípus: '{chart}' (használható: bars|pie|table).",
    not_configured: "A kártya nincs beállítva.",
    no_sensors: "Ehhez a követőhöz nem található Entity State Tracker érzékelő.",
    sensors_unavailable: "A követő érzékelői jelenleg nem érhetők el.",
    no_frames_match: "Egy időszak sem felel meg a beállított szűrőnek.",
    members_heading: "Tagok · élő állapot",
    entity_unavailable: "nem elérhető",
    state_unknown: "ismeretlen",
    tracking_unavailable: "Követés: {name} · nem elérhető",
    tracking_now: "Követés: {name} · most {state}",
    since_time: "{time} óta",
    changed_min_ago_one: "{n} perce változott",
    changed_min_ago_other: "{n} perce változott",
    changed_h_ago_one: "{n} órája változott",
    changed_h_ago_other: "{n} órája változott",
    changed_d_ago_one: "{n} napja változott",
    changed_d_ago_other: "{n} napja változott",
    data_since: "{date} óta",
    duration_s: "{n} mp",
    duration_min: "{n} perc",
    duration_h: "{n} ó",
    duration_d: "{n} nap",
    visits_one: "{count} alkalom",
    visits_other: "{count} alkalom",
    tooltip_avg: "átl. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "átl. {duration} alkalmanként",
    tracked_states_group: "követett állapotok",
    tracked_slice: "követett",
    compliance_met: "Megfelelő · {pct}",
    compliance_unmet: "Nem megfelelő · {pct}",
    compliance_score: "megfelelőség {pct}",
    tracked_state_line: "Követett állapot: {states}",
    tracked_states_line: "Követett állapotok: {states}",
    compliance_target: "Megfelelőségi cél ≥ {threshold}%",
    compliance: "Megfelelőség",
    column_frame: "Időszak",
    column_duration: "Időtartam",
    slice_no_data: "Nincs adat",
    slice_untracked: "egyéb",
    more_states_one: "… további {count}",
    more_states_other: "… további {count}",
    editor_tracker: "Követő",
    editor_tracker_not_found: "{id} (nem található)",
    editor_no_trackers: "Nem található Entity State Tracker követő. Először adjon hozzá egyet a Beállítások → Eszközök és szolgáltatások menüben.",
    editor_tracker_hint: "Válassza ki a megjelenítendő követőt — a kártya automatikusan megtalálja az összes időszakát.",
    editor_chart: "Diagram",
    editor_chart_bars: "Sávok (időszakonként egy sor)",
    editor_chart_pie: "Kördiagram (időszakonként egy fánk)",
    editor_chart_table: "Táblázat (állapotok időszakonként csoportosítva)",
    editor_frames: "Időszakok",
    editor_frames_hint: "Mely időszakok jelenjenek meg (a kördiagram mindegyikhez egy fánkot rajzol). Ha egy sincs bejelölve, mind megjelenik.",
    editor_compliance_pie: "Megfelelőségi mérő megjelenítése",
    editor_compliance_pie_hint: "A megfelelőségi pontszámot mutató mérőt ad az állapot-kördiagram mellé (zöld, ha a cél teljesül, piros, ha nem).",
    editor_group_members: "Csoporttagok megjelenítése",
    editor_group_members_hint: "A követett entitás egy csoport — a diagram alatt felsorolja a tagjait az aktuális élő állapotukkal. Csak élő állapotokat mutat, nem a követett előzményeket.",
    editor_show_states: "Állapotonkénti lebontás megjelenítése",
    editor_show_states_hint: "Állapotonkénti táblázatot ad minden időszak összesítése alá. Alapértelmezetten ki van kapcsolva — a táblázat csak az időszakok összesítéseit mutatja.",
    editor_limit_states: "Legfeljebb 5 állapot időszakonként",
    editor_limit_states_hint: "Minden időszakban az 5 legnagyobb állapotot mutatja; a többi egy „… további N” sorba kerül, összesített százalékukkal.",
    editor_title: "Cím (opcionális)",
    editor_title_placeholder: "Alapértelmezés: a követő neve",
  },
  it: {
    card_description: "Tempo per stato e metriche di transizione per intervallo — barre, torta o tabella.",
    error_no_tracker_id: "Devi definire un 'tracker_id' nella configurazione della scheda.",
    error_unknown_chart: "Tipo di grafico '{chart}' sconosciuto (usa bars|pie|table).",
    not_configured: "Scheda non configurata.",
    no_sensors: "Nessun sensore Entity State Tracker trovato per questo tracker.",
    sensors_unavailable: "I sensori di questo tracker non sono disponibili al momento.",
    no_frames_match: "Nessun intervallo corrisponde al filtro configurato.",
    members_heading: "Membri · stato attuale",
    entity_unavailable: "non disponibile",
    state_unknown: "sconosciuto",
    tracking_unavailable: "Monitoraggio: {name} · non disponibile",
    tracking_now: "Monitoraggio: {name} · ora {state}",
    since_time: "dalle {time}",
    changed_min_ago_one: "cambiato {n} min fa",
    changed_min_ago_many: "cambiato {n} min fa",
    changed_min_ago_other: "cambiato {n} min fa",
    changed_h_ago_one: "cambiato {n} h fa",
    changed_h_ago_many: "cambiato {n} h fa",
    changed_h_ago_other: "cambiato {n} h fa",
    changed_d_ago_one: "cambiato {n} g fa",
    changed_d_ago_many: "cambiato {n} g fa",
    changed_d_ago_other: "cambiato {n} g fa",
    data_since: "dal {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} g",
    visits_one: "{count} visita",
    visits_many: "{count} visite",
    visits_other: "{count} visite",
    tooltip_avg: "media {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "media {duration} per visita",
    tracked_states_group: "stati monitorati",
    tracked_slice: "monitorato",
    compliance_met: "Conforme · {pct}",
    compliance_unmet: "Non conforme · {pct}",
    compliance_score: "conformità {pct}",
    tracked_state_line: "Stato monitorato: {states}",
    tracked_states_line: "Stati monitorati: {states}",
    compliance_target: "Obiettivo di conformità ≥ {threshold}%",
    compliance: "Conformità",
    column_frame: "Intervallo",
    column_duration: "Durata",
    slice_no_data: "Nessun dato",
    slice_untracked: "altro",
    more_states_one: "… {count} altro",
    more_states_many: "… altri {count}",
    more_states_other: "… altri {count}",
    editor_tracker: "Tracker",
    editor_tracker_not_found: "{id} (non trovato)",
    editor_no_trackers: "Nessun tracker Entity State Tracker trovato. Aggiungine prima uno da Impostazioni → Dispositivi e servizi.",
    editor_tracker_hint: "Scegli il tracker da mostrare — la scheda trova automaticamente tutti i suoi intervalli.",
    editor_chart: "Grafico",
    editor_chart_bars: "Barre (una riga per intervallo)",
    editor_chart_pie: "Torta (una ciambella per intervallo)",
    editor_chart_table: "Tabella (stati raggruppati per intervallo)",
    editor_frames: "Intervalli",
    editor_frames_hint: "Quali intervalli mostrare (la torta disegna una ciambella per ciascuno). Nessuno selezionato = tutti gli intervalli.",
    editor_compliance_pie: "Mostra indicatore di conformità",
    editor_compliance_pie_hint: "Aggiunge un indicatore del punteggio di conformità (verde se l'obiettivo è raggiunto, rosso altrimenti) accanto alla torta degli stati.",
    editor_group_members: "Mostra membri del gruppo",
    editor_group_members_hint: "L'entità monitorata è un gruppo — elenca i suoi membri con il loro stato attuale sotto il grafico. Mostra solo gli stati attuali, non la cronologia monitorata.",
    editor_show_states: "Mostra ripartizione per stato",
    editor_show_states_hint: "Aggiunge una tabella per stato sotto il totale di ogni intervallo. Disattivato per impostazione predefinita — la tabella mostra solo i totali degli intervalli.",
    editor_limit_states: "Limita a 5 stati per intervallo",
    editor_limit_states_hint: "Mostra i 5 stati principali di ogni intervallo; gli altri vengono raggruppati in una riga «… altri N» con la loro % complessiva.",
    editor_title: "Titolo (facoltativo)",
    editor_title_placeholder: "Predefinito: il nome del tracker",
  },
  ja: {
    card_description: "時間枠ごとの状態滞在時間と遷移の指標 — 棒グラフ、円グラフ、表。",
    error_no_tracker_id: "カードの設定で「tracker_id」を指定する必要があります。",
    error_unknown_chart: "不明なグラフの種類「{chart}」です（bars|pie|table を使用してください）。",
    not_configured: "カードが設定されていません。",
    no_sensors: "このトラッカーの Entity State Tracker センサーが見つかりません。",
    sensors_unavailable: "このトラッカーのセンサーは現在利用できません。",
    no_frames_match: "設定したフィルターに一致する時間枠がありません。",
    members_heading: "メンバー · 現在の状態",
    entity_unavailable: "利用不可",
    state_unknown: "不明",
    tracking_unavailable: "追跡中: {name} · 利用不可",
    tracking_now: "追跡中: {name} · 現在 {state}",
    since_time: "{time} から",
    changed_min_ago_other: "{n}分前に変化",
    changed_h_ago_other: "{n}時間前に変化",
    changed_d_ago_other: "{n}日前に変化",
    data_since: "{date} 以降のデータ",
    duration_s: "{n}秒",
    duration_min: "{n}分",
    duration_h: "{n}時間",
    duration_d: "{n}日",
    visits_other: "{count}回",
    tooltip_avg: "平均 {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "1回あたり平均 {duration}",
    tracked_states_group: "追跡状態",
    tracked_slice: "追跡対象",
    compliance_met: "準拠 · {pct}",
    compliance_unmet: "非準拠 · {pct}",
    compliance_score: "コンプライアンス {pct}",
    tracked_state_line: "追跡状態: {states}",
    tracked_states_line: "追跡状態: {states}",
    compliance_target: "コンプライアンス目標 ≥ {threshold}%",
    compliance: "コンプライアンス",
    column_frame: "時間枠",
    column_duration: "継続時間",
    slice_no_data: "データなし",
    slice_untracked: "その他",
    more_states_other: "… 他 {count} 件",
    editor_tracker: "トラッカー",
    editor_tracker_not_found: "{id}（見つかりません）",
    editor_no_trackers: "Entity State Tracker のトラッカーが見つかりません。先に「設定 → デバイスとサービス」から追加してください。",
    editor_tracker_hint: "表示するトラッカーを選択します — カードはその時間枠をすべて自動的に検出します。",
    editor_chart: "グラフ",
    editor_chart_bars: "棒グラフ（時間枠ごとに1行）",
    editor_chart_pie: "円グラフ（時間枠ごとにドーナツ1つ）",
    editor_chart_table: "表（時間枠ごとに状態をまとめる）",
    editor_frames: "時間枠",
    editor_frames_hint: "表示する時間枠（円グラフはそれぞれにドーナツを1つ描画します）。何も選択しない場合はすべての時間枠を表示します。",
    editor_compliance_pie: "コンプライアンスゲージを表示",
    editor_compliance_pie_hint: "状態の円グラフの横にコンプライアンススコアのゲージを追加します（目標を達成すると緑、未達成なら赤）。",
    editor_group_members: "グループのメンバーを表示",
    editor_group_members_hint: "追跡対象のエンティティはグループです — グラフの下にメンバーと現在の状態を一覧表示します。表示されるのは現在の状態のみで、追跡履歴ではありません。",
    editor_show_states: "状態別の内訳を表示",
    editor_show_states_hint: "各時間枠の合計の下に状態別の表を追加します。既定ではオフ — 表には時間枠の合計のみが表示されます。",
    editor_limit_states: "時間枠ごとに5状態までに制限",
    editor_limit_states_hint: "各時間枠の上位5つの状態を表示し、残りは合計 % とともに「… 他 N 件」の行にまとめます。",
    editor_title: "タイトル（任意）",
    editor_title_placeholder: "未入力の場合はトラッカー名を使用",
  },
  ko: {
    card_description: "기간별 상태 지속 시간과 전환 지표 — 막대, 원형 또는 표.",
    error_no_tracker_id: "카드 구성에 'tracker_id'를 지정해야 합니다.",
    error_unknown_chart: "알 수 없는 차트 유형 '{chart}'입니다(bars|pie|table 중 하나를 사용하세요).",
    not_configured: "카드가 구성되지 않았습니다.",
    no_sensors: "이 추적기에 대한 Entity State Tracker 센서를 찾을 수 없습니다.",
    sensors_unavailable: "이 추적기의 센서를 지금은 사용할 수 없습니다.",
    no_frames_match: "구성된 필터와 일치하는 기간이 없습니다.",
    members_heading: "구성원 · 실시간 상태",
    entity_unavailable: "사용 불가",
    state_unknown: "알 수 없음",
    tracking_unavailable: "추적 중: {name} · 사용 불가",
    tracking_now: "추적 중: {name} · 현재 {state}",
    since_time: "{time}부터",
    changed_min_ago_other: "{n}분 전 변경됨",
    changed_h_ago_other: "{n}시간 전 변경됨",
    changed_d_ago_other: "{n}일 전 변경됨",
    data_since: "{date}부터",
    duration_s: "{n}초",
    duration_min: "{n}분",
    duration_h: "{n}시간",
    duration_d: "{n}일",
    visits_other: "{count}회 방문",
    tooltip_avg: "평균 {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "방문당 평균 {duration}",
    tracked_states_group: "추적 상태",
    tracked_slice: "추적됨",
    compliance_met: "준수 · {pct}",
    compliance_unmet: "미준수 · {pct}",
    compliance_score: "준수율 {pct}",
    tracked_state_line: "추적 상태: {states}",
    tracked_states_line: "추적 상태: {states}",
    compliance_target: "준수 목표 ≥ {threshold}%",
    compliance: "준수",
    column_frame: "기간",
    column_duration: "지속 시간",
    slice_no_data: "데이터 없음",
    slice_untracked: "기타",
    more_states_other: "… 외 {count}개",
    editor_tracker: "추적기",
    editor_tracker_not_found: "{id} (찾을 수 없음)",
    editor_no_trackers: "Entity State Tracker 추적기가 없습니다. 먼저 설정 → 기기 및 서비스에서 추가하세요.",
    editor_tracker_hint: "표시할 추적기를 선택하세요 — 카드가 모든 기간을 자동으로 찾습니다.",
    editor_chart: "차트",
    editor_chart_bars: "막대(기간당 한 줄)",
    editor_chart_pie: "원형(기간당 도넛 하나)",
    editor_chart_table: "표(기간별로 상태 묶음)",
    editor_frames: "기간",
    editor_frames_hint: "표시할 기간(원형은 기간마다 도넛 하나씩 표시). 선택하지 않으면 모든 기간이 표시됩니다.",
    editor_compliance_pie: "준수 게이지 표시",
    editor_compliance_pie_hint: "상태 원형 차트 옆에 준수 점수 게이지를 추가합니다(목표 달성 시 녹색, 미달 시 빨간색).",
    editor_group_members: "그룹 구성원 표시",
    editor_group_members_hint: "추적 중인 엔티티는 그룹입니다 — 차트 아래에 구성원과 현재 실시간 상태를 나열합니다. 추적 기록이 아닌 실시간 상태만 표시합니다.",
    editor_show_states: "상태별 분석 표시",
    editor_show_states_hint: "각 기간 합계 아래에 상태별 표를 추가합니다. 기본값은 꺼짐이며, 이때 표에는 기간 합계만 표시됩니다.",
    editor_limit_states: "기간당 상태 5개로 제한",
    editor_limit_states_hint: "각 기간에서 상위 5개 상태를 표시하고, 나머지는 합산 %와 함께 “… 외 N개” 행으로 묶습니다.",
    editor_title: "제목(선택 사항)",
    editor_title_placeholder: "기본값은 추적기 이름입니다",
  },
  lt: {
    card_description: "Laikas būsenose ir perėjimai pagal tarpsnius — juostos, skritulinė diagrama ar lentelė.",
    error_no_tracker_id: "Kortelės konfigūracijoje turite nurodyti 'tracker_id'.",
    error_unknown_chart: "Nežinomas diagramos tipas '{chart}' (naudokite bars|pie|table).",
    not_configured: "Kortelė nesukonfigūruota.",
    no_sensors: "Šiam sekikliui nerasta Entity State Tracker jutiklių.",
    sensors_unavailable: "Šio sekiklio jutikliai šiuo metu nepasiekiami.",
    no_frames_match: "Nė vienas tarpsnis neatitinka nustatyto filtro.",
    members_heading: "Nariai · dabartinė būsena",
    entity_unavailable: "nepasiekiamas",
    state_unknown: "nežinoma",
    tracking_unavailable: "Sekama: {name} · nepasiekiamas",
    tracking_now: "Sekama: {name} · dabar {state}",
    since_time: "nuo {time}",
    changed_min_ago_one: "pasikeitė prieš {n} min.",
    changed_min_ago_few: "pasikeitė prieš {n} min.",
    changed_min_ago_many: "pasikeitė prieš {n} min.",
    changed_min_ago_other: "pasikeitė prieš {n} min.",
    changed_h_ago_one: "pasikeitė prieš {n} val.",
    changed_h_ago_few: "pasikeitė prieš {n} val.",
    changed_h_ago_many: "pasikeitė prieš {n} val.",
    changed_h_ago_other: "pasikeitė prieš {n} val.",
    changed_d_ago_one: "pasikeitė prieš {n} d.",
    changed_d_ago_few: "pasikeitė prieš {n} d.",
    changed_d_ago_many: "pasikeitė prieš {n} d.",
    changed_d_ago_other: "pasikeitė prieš {n} d.",
    data_since: "duomenys nuo {date}",
    duration_s: "{n} s",
    duration_min: "{n} min.",
    duration_h: "{n} val.",
    duration_d: "{n} d.",
    visits_one: "{count} kartas",
    visits_few: "{count} kartai",
    visits_many: "{count} karto",
    visits_other: "{count} kartų",
    tooltip_avg: "vid. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "vid. {duration} per kartą",
    tracked_states_group: "sekamos būsenos",
    tracked_slice: "sekamos",
    compliance_met: "Atitinka · {pct}",
    compliance_unmet: "Neatitinka · {pct}",
    compliance_score: "atitiktis {pct}",
    tracked_state_line: "Sekama būsena: {states}",
    tracked_states_line: "Sekamos būsenos: {states}",
    compliance_target: "Atitikties tikslas ≥ {threshold}%",
    compliance: "Atitiktis",
    column_frame: "Tarpsnis",
    column_duration: "Trukmė",
    slice_no_data: "Nėra duomenų",
    slice_untracked: "kita",
    more_states_one: "… dar {count}",
    more_states_few: "… dar {count}",
    more_states_many: "… dar {count}",
    more_states_other: "… dar {count}",
    editor_tracker: "Sekiklis",
    editor_tracker_not_found: "{id} (nerastas)",
    editor_no_trackers: "Nerasta Entity State Tracker sekiklių. Pirmiausia pridėkite sekiklį per „Nustatymai → Įrenginiai ir paslaugos“.",
    editor_tracker_hint: "Pasirinkite, kurį sekiklį rodyti — kortelė visus jo tarpsnius suras automatiškai.",
    editor_chart: "Diagrama",
    editor_chart_bars: "Juostos (po eilutę kiekvienam tarpsniui)",
    editor_chart_pie: "Skritulinė (po žiedą kiekvienam tarpsniui)",
    editor_chart_table: "Lentelė (būsenos sugrupuotos pagal tarpsnį)",
    editor_frames: "Tarpsniai",
    editor_frames_hint: "Kuriuos tarpsnius rodyti (skritulinė diagrama kiekvienam nubraižo po žiedą). Nieko nepažymėjus — visi tarpsniai.",
    editor_compliance_pie: "Rodyti atitikties matuoklį",
    editor_compliance_pie_hint: "Šalia būsenų skritulinės diagramos prideda atitikties balo matuoklį (žalias, kai tikslas pasiektas, raudonas — kai ne).",
    editor_group_members: "Rodyti grupės narius",
    editor_group_members_hint: "Sekamas objektas yra grupė — po diagrama išvardijami jos nariai su dabartine būsena. Rodomos tik dabartinės būsenos, ne sekama istorija.",
    editor_show_states: "Rodyti suskirstymą pagal būsenas",
    editor_show_states_hint: "Po kiekvieno tarpsnio sumos prideda lentelę pagal būsenas. Pagal nutylėjimą išjungta — lentelėje rodomos tik tarpsnių sumos.",
    editor_limit_states: "Riboti iki 5 būsenų tarpsnyje",
    editor_limit_states_hint: "Rodo 5 didžiausias kiekvieno tarpsnio būsenas; likusios sutraukiamos į eilutę „… dar N“ su bendru %.",
    editor_title: "Pavadinimas (neprivaloma)",
    editor_title_placeholder: "Pagal nutylėjimą — sekiklio pavadinimas",
  },
  lv: {
    card_description: "Laiks stāvoklī un pāreju rādītāji pa periodiem — stabiņi, sektoru diagramma vai tabula.",
    error_no_tracker_id: "Kartītes konfigurācijā jānorāda 'tracker_id'.",
    error_unknown_chart: "Nezināms diagrammas veids '{chart}' (izmantojiet bars|pie|table).",
    not_configured: "Kartīte nav konfigurēta.",
    no_sensors: "Šim sekotājam nav atrasts neviens Entity State Tracker sensors.",
    sensors_unavailable: "Šī sekotāja sensori pašlaik nav pieejami.",
    no_frames_match: "Konfigurētajam filtram neatbilst neviens periods.",
    members_heading: "Dalībnieki · pašreizējais stāvoklis",
    entity_unavailable: "nav pieejams",
    state_unknown: "nezināms",
    tracking_unavailable: "Sekošana: {name} · nav pieejams",
    tracking_now: "Sekošana: {name} · tagad {state}",
    since_time: "kopš {time}",
    changed_min_ago_zero: "mainījās pirms {n} min",
    changed_min_ago_one: "mainījās pirms {n} min",
    changed_min_ago_other: "mainījās pirms {n} min",
    changed_h_ago_zero: "mainījās pirms {n} h",
    changed_h_ago_one: "mainījās pirms {n} h",
    changed_h_ago_other: "mainījās pirms {n} h",
    changed_d_ago_zero: "mainījās pirms {n} d",
    changed_d_ago_one: "mainījās pirms {n} d",
    changed_d_ago_other: "mainījās pirms {n} d",
    data_since: "dati kopš {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_zero: "{count} reizes",
    visits_one: "{count} reize",
    visits_other: "{count} reizes",
    tooltip_avg: "vid. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "vidēji {duration} reizē",
    tracked_states_group: "sekojamie stāvokļi",
    tracked_slice: "sekojamie",
    compliance_met: "Atbilstošs · {pct}",
    compliance_unmet: "Neatbilstošs · {pct}",
    compliance_score: "atbilstība {pct}",
    tracked_state_line: "Sekojamais stāvoklis: {states}",
    tracked_states_line: "Sekojamie stāvokļi: {states}",
    compliance_target: "Atbilstības mērķis ≥ {threshold}%",
    compliance: "Atbilstība",
    column_frame: "Periods",
    column_duration: "Ilgums",
    slice_no_data: "Nav datu",
    slice_untracked: "citi",
    more_states_zero: "… vēl {count}",
    more_states_one: "… vēl {count}",
    more_states_other: "… vēl {count}",
    editor_tracker: "Sekotājs",
    editor_tracker_not_found: "{id} (nav atrasts)",
    editor_no_trackers: "Nav atrasts neviens Entity State Tracker sekotājs. Vispirms pievienojiet to sadaļā Iestatījumi → Ierīces un pakalpojumi.",
    editor_tracker_hint: "Izvēlieties rādāmo sekotāju — kartīte automātiski atradīs visus tā periodus.",
    editor_chart: "Diagramma",
    editor_chart_bars: "Stabiņi (viena rinda katram periodam)",
    editor_chart_pie: "Sektoru diagramma (gredzens katram periodam)",
    editor_chart_table: "Tabula (stāvokļi grupēti pa periodiem)",
    editor_frames: "Periodi",
    editor_frames_hint: "Kurus periodus rādīt (sektoru diagramma katram zīmē vienu gredzenu). Ja nekas nav atzīmēts — visi periodi.",
    editor_compliance_pie: "Rādīt atbilstības mērītāju",
    editor_compliance_pie_hint: "Blakus stāvokļu sektoru diagrammai pievieno atbilstības vērtējuma mērītāju (zaļš, ja mērķis sasniegts, sarkans, ja nav).",
    editor_group_members: "Rādīt grupas dalībniekus",
    editor_group_members_hint: "Sekotā entītija ir grupa — zem diagrammas tiek parādīti tās dalībnieki ar pašreizējo stāvokli. Rāda tikai pašreizējos stāvokļus, nevis sekošanas vēsturi.",
    editor_show_states: "Rādīt sadalījumu pa stāvokļiem",
    editor_show_states_hint: "Zem katra perioda kopsummas pievieno tabulu pa stāvokļiem. Pēc noklusējuma izslēgts — tabulā redzamas tikai periodu kopsummas.",
    editor_limit_states: "Ne vairāk kā 5 stāvokļi periodā",
    editor_limit_states_hint: "Katrā periodā rāda 5 galvenos stāvokļus; pārējie tiek apvienoti rindā „… vēl N” ar to kopējo %.",
    editor_title: "Virsraksts (neobligāts)",
    editor_title_placeholder: "Pēc noklusējuma — sekotāja nosaukums",
  },
  nb: {
    card_description: "Tid i tilstand og overgangsmålinger per tidsrom — stolper, sektor eller tabell.",
    error_no_tracker_id: "Du må angi en 'tracker_id' i kortkonfigurasjonen.",
    error_unknown_chart: "Ukjent diagramtype '{chart}' (bruk bars|pie|table).",
    not_configured: "Kortet er ikke konfigurert.",
    no_sensors: "Fant ingen Entity State Tracker-sensorer for denne sporeren.",
    sensors_unavailable: "Sensorene til denne sporeren er utilgjengelige akkurat nå.",
    no_frames_match: "Ingen tidsrom passer til det konfigurerte filteret.",
    members_heading: "Medlemmer · sanntidstilstand",
    entity_unavailable: "utilgjengelig",
    state_unknown: "ukjent",
    tracking_unavailable: "Sporing: {name} · utilgjengelig",
    tracking_now: "Sporing: {name} · nå {state}",
    since_time: "siden {time}",
    changed_min_ago_one: "endret for {n} min siden",
    changed_min_ago_other: "endret for {n} min siden",
    changed_h_ago_one: "endret for {n} t siden",
    changed_h_ago_other: "endret for {n} t siden",
    changed_d_ago_one: "endret for {n} d siden",
    changed_d_ago_other: "endret for {n} d siden",
    data_since: "data siden {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} t",
    duration_d: "{n} d",
    visits_one: "{count} besøk",
    visits_other: "{count} besøk",
    tooltip_avg: "snitt {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "snitt {duration} per besøk",
    tracked_states_group: "sporede tilstander",
    tracked_slice: "sporet",
    compliance_met: "Samsvarende · {pct}",
    compliance_unmet: "Ikke samsvarende · {pct}",
    compliance_score: "samsvar {pct}",
    tracked_state_line: "Sporet tilstand: {states}",
    tracked_states_line: "Sporede tilstander: {states}",
    compliance_target: "Samsvarsmål ≥ {threshold}%",
    compliance: "Samsvar",
    column_frame: "Tidsrom",
    column_duration: "Varighet",
    slice_no_data: "Ingen data",
    slice_untracked: "annet",
    more_states_one: "… {count} til",
    more_states_other: "… {count} til",
    editor_tracker: "Sporer",
    editor_tracker_not_found: "{id} (ikke funnet)",
    editor_no_trackers: "Fant ingen Entity State Tracker-sporere. Legg til en via Innstillinger → Enheter og tjenester først.",
    editor_tracker_hint: "Velg sporeren som skal vises — kortet finner alle tidsrommene automatisk.",
    editor_chart: "Diagram",
    editor_chart_bars: "Stolper (én rad per tidsrom)",
    editor_chart_pie: "Sektor (én smultring per tidsrom)",
    editor_chart_table: "Tabell (tilstander gruppert etter tidsrom)",
    editor_frames: "Tidsrom",
    editor_frames_hint: "Hvilke tidsrom som skal vises (sektor tegner én smultring for hvert). Ingen avkrysset = alle tidsrom.",
    editor_compliance_pie: "Vis samsvarsmåler",
    editor_compliance_pie_hint: "Legger til en måler for samsvarsscore (grønn når målet er nådd, rød ellers) ved siden av tilstandssektoren.",
    editor_group_members: "Vis gruppemedlemmer",
    editor_group_members_hint: "Den sporede entiteten er en gruppe — vis medlemmene med gjeldende sanntidstilstand under diagrammet. Viser bare sanntidstilstander, ikke sporet historikk.",
    editor_show_states: "Vis fordeling per tilstand",
    editor_show_states_hint: "Legger til en tabell med fordeling per tilstand under totalen for hvert tidsrom. Av som standard — tabellen viser bare totaler per tidsrom.",
    editor_limit_states: "Begrens til 5 tilstander per tidsrom",
    editor_limit_states_hint: "Viser de 5 største tilstandene i hvert tidsrom; resten slås sammen til en «… N til»-rad med samlet %.",
    editor_title: "Tittel (valgfritt)",
    editor_title_placeholder: "Standard er sporerens navn",
  },
  nl: {
    card_description: "Tijd per toestand en overgangsstatistieken per tijdvak — balken, cirkel of tabel.",
    error_no_tracker_id: "Je moet een 'tracker_id' opgeven in de kaartconfiguratie.",
    error_unknown_chart: "Onbekend grafiektype '{chart}' (gebruik bars|pie|table).",
    not_configured: "Kaart niet geconfigureerd.",
    no_sensors: "Geen Entity State Tracker-sensoren gevonden voor deze tracker.",
    sensors_unavailable: "De sensoren van deze tracker zijn momenteel niet beschikbaar.",
    no_frames_match: "Geen tijdvakken komen overeen met het ingestelde filter.",
    members_heading: "Leden · live toestand",
    entity_unavailable: "niet beschikbaar",
    state_unknown: "onbekend",
    tracking_unavailable: "Volgt: {name} · niet beschikbaar",
    tracking_now: "Volgt: {name} · nu {state}",
    since_time: "sinds {time}",
    changed_min_ago_one: "{n} min geleden gewijzigd",
    changed_min_ago_other: "{n} min geleden gewijzigd",
    changed_h_ago_one: "{n} u geleden gewijzigd",
    changed_h_ago_other: "{n} u geleden gewijzigd",
    changed_d_ago_one: "{n} d geleden gewijzigd",
    changed_d_ago_other: "{n} d geleden gewijzigd",
    data_since: "sinds {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} u",
    duration_d: "{n} d",
    visits_one: "{count} bezoek",
    visits_other: "{count} bezoeken",
    tooltip_avg: "gem. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "gem. {duration} per bezoek",
    tracked_states_group: "gevolgde toestanden",
    tracked_slice: "gevolgd",
    compliance_met: "Conform · {pct}",
    compliance_unmet: "Niet conform · {pct}",
    compliance_score: "naleving {pct}",
    tracked_state_line: "Gevolgde toestand: {states}",
    tracked_states_line: "Gevolgde toestanden: {states}",
    compliance_target: "Nalevingsdoel ≥ {threshold}%",
    compliance: "Naleving",
    column_frame: "Tijdvak",
    column_duration: "Duur",
    slice_no_data: "Geen gegevens",
    slice_untracked: "overig",
    more_states_one: "… nog {count}",
    more_states_other: "… nog {count}",
    editor_tracker: "Tracker",
    editor_tracker_not_found: "{id} (niet gevonden)",
    editor_no_trackers: "Geen Entity State Tracker-trackers gevonden. Voeg er eerst een toe via Instellingen → Apparaten & diensten.",
    editor_tracker_hint: "Kies de tracker die je wilt tonen — de kaart vindt automatisch al zijn tijdvakken.",
    editor_chart: "Grafiek",
    editor_chart_bars: "Balken (één rij per tijdvak)",
    editor_chart_pie: "Cirkel (één donut per tijdvak)",
    editor_chart_table: "Tabel (toestanden gegroepeerd per tijdvak)",
    editor_frames: "Tijdvakken",
    editor_frames_hint: "Welke tijdvakken worden getoond (bij cirkel wordt per tijdvak een donut getekend). Niets aangevinkt = alle tijdvakken.",
    editor_compliance_pie: "Nalevingsmeter tonen",
    editor_compliance_pie_hint: "Voegt naast de toestandscirkel een meter voor de nalevingsscore toe (groen als het doel is gehaald, rood als dat niet zo is).",
    editor_group_members: "Groepsleden tonen",
    editor_group_members_hint: "De gevolgde entiteit is een groep — toon de leden met hun huidige live toestand onder de grafiek. Toont alleen live toestanden, geen gevolgde geschiedenis.",
    editor_show_states: "Uitsplitsing per toestand tonen",
    editor_show_states_hint: "Voegt onder het totaal van elk tijdvak een tabel per toestand toe. Standaard uit — de tabel toont alleen de totalen per tijdvak.",
    editor_limit_states: "Beperken tot 5 toestanden per tijdvak",
    editor_limit_states_hint: "Toont de 5 grootste toestanden per tijdvak; de rest wordt samengevoegd in een rij „… nog N” met hun gezamenlijke %.",
    editor_title: "Titel (optioneel)",
    editor_title_placeholder: "Standaard de naam van de tracker",
  },
  pl: {
    card_description: "Czas w stanach i statystyki zmian w każdym przedziale — słupki, wykres kołowy lub tabela.",
    error_no_tracker_id: "Musisz zdefiniować 'tracker_id' w konfiguracji karty.",
    error_unknown_chart: "Nieznany typ wykresu '{chart}' (użyj bars|pie|table).",
    not_configured: "Karta nie jest skonfigurowana.",
    no_sensors: "Nie znaleziono czujników Entity State Tracker dla tego trackera.",
    sensors_unavailable: "Czujniki tego trackera są obecnie niedostępne.",
    no_frames_match: "Żaden przedział nie pasuje do skonfigurowanego filtra.",
    members_heading: "Członkowie · stan bieżący",
    entity_unavailable: "niedostępny",
    state_unknown: "nieznany",
    tracking_unavailable: "Śledzenie: {name} · niedostępny",
    tracking_now: "Śledzenie: {name} · teraz {state}",
    since_time: "od {time}",
    changed_min_ago_one: "zmiana {n} min temu",
    changed_min_ago_few: "zmiana {n} min temu",
    changed_min_ago_many: "zmiana {n} min temu",
    changed_min_ago_other: "zmiana {n} min temu",
    changed_h_ago_one: "zmiana {n} godz. temu",
    changed_h_ago_few: "zmiana {n} godz. temu",
    changed_h_ago_many: "zmiana {n} godz. temu",
    changed_h_ago_other: "zmiana {n} godz. temu",
    changed_d_ago_one: "zmiana {n} dzień temu",
    changed_d_ago_few: "zmiana {n} dni temu",
    changed_d_ago_many: "zmiana {n} dni temu",
    changed_d_ago_other: "zmiana {n} dnia temu",
    data_since: "dane od {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} pobyt",
    visits_few: "{count} pobyty",
    visits_many: "{count} pobytów",
    visits_other: "{count} pobytu",
    tooltip_avg: "śr. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "śr. {duration} na pobyt",
    tracked_states_group: "śledzone stany",
    tracked_slice: "śledzone",
    compliance_met: "Zgodny · {pct}",
    compliance_unmet: "Niezgodny · {pct}",
    compliance_score: "zgodność {pct}",
    tracked_state_line: "Śledzony stan: {states}",
    tracked_states_line: "Śledzone stany: {states}",
    compliance_target: "Cel zgodności ≥ {threshold}%",
    compliance: "Zgodność",
    column_frame: "Przedział",
    column_duration: "Czas",
    slice_no_data: "Brak danych",
    slice_untracked: "inne",
    more_states_one: "… jeszcze {count}",
    more_states_few: "… jeszcze {count}",
    more_states_many: "… jeszcze {count}",
    more_states_other: "… jeszcze {count}",
    editor_tracker: "Tracker",
    editor_tracker_not_found: "{id} (nie znaleziono)",
    editor_no_trackers: "Nie znaleziono trackerów Entity State Tracker. Najpierw dodaj jeden w Ustawienia → Urządzenia oraz usługi.",
    editor_tracker_hint: "Wybierz tracker do wyświetlenia — karta sama znajdzie wszystkie jego przedziały.",
    editor_chart: "Wykres",
    editor_chart_bars: "Słupki (jeden wiersz na przedział)",
    editor_chart_pie: "Kołowy (pierścień dla każdego przedziału)",
    editor_chart_table: "Tabela (stany pogrupowane według przedziałów)",
    editor_frames: "Przedziały",
    editor_frames_hint: "Które przedziały wyświetlać (wykres kołowy rysuje pierścień dla każdego). Brak zaznaczenia = wszystkie przedziały.",
    editor_compliance_pie: "Pokaż wskaźnik zgodności",
    editor_compliance_pie_hint: "Dodaje obok kołowego wykresu stanów wskaźnik wyniku zgodności (zielony, gdy cel jest osiągnięty, czerwony, gdy nie).",
    editor_group_members: "Pokaż członków grupy",
    editor_group_members_hint: "Śledzona encja jest grupą — pod wykresem zostanie wyświetlona lista jej członków z ich bieżącym stanem. Pokazuje tylko stany bieżące, nie śledzoną historię.",
    editor_show_states: "Pokaż podział na stany",
    editor_show_states_hint: "Dodaje tabelę stanów pod sumą każdego przedziału. Domyślnie wyłączone — tabela pokazuje tylko sumy przedziałów.",
    editor_limit_states: "Ogranicz do 5 stanów na przedział",
    editor_limit_states_hint: "Pokazuje 5 głównych stanów w każdym przedziale; pozostałe są zwijane do wiersza „… jeszcze N” z ich łącznym udziałem w %.",
    editor_title: "Tytuł (opcjonalnie)",
    editor_title_placeholder: "Domyślnie nazwa trackera",
  },
  pt: {
    card_description: "Métricas de tempo em estado e de transições por período — barras, circular ou tabela.",
    error_no_tracker_id: "Tem de definir um 'tracker_id' na configuração do cartão.",
    error_unknown_chart: "Tipo de gráfico desconhecido '{chart}' (use bars|pie|table).",
    not_configured: "Cartão não configurado.",
    no_sensors: "Nenhum sensor do Entity State Tracker encontrado para este rastreador.",
    sensors_unavailable: "Os sensores deste rastreador estão indisponíveis de momento.",
    no_frames_match: "Nenhum período corresponde ao filtro configurado.",
    members_heading: "Membros · estado atual",
    entity_unavailable: "indisponível",
    state_unknown: "desconhecido",
    tracking_unavailable: "A rastrear: {name} · indisponível",
    tracking_now: "A rastrear: {name} · agora {state}",
    since_time: "desde as {time}",
    changed_min_ago_one: "alterado há {n} min",
    changed_min_ago_many: "alterado há {n} min",
    changed_min_ago_other: "alterado há {n} min",
    changed_h_ago_one: "alterado há {n} h",
    changed_h_ago_many: "alterado há {n} h",
    changed_h_ago_other: "alterado há {n} h",
    changed_d_ago_one: "alterado há {n} dia",
    changed_d_ago_many: "alterado há {n} dias",
    changed_d_ago_other: "alterado há {n} dias",
    data_since: "dados desde {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} visita",
    visits_many: "{count} visitas",
    visits_other: "{count} visitas",
    tooltip_avg: "média {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "média de {duration} por visita",
    tracked_states_group: "estados rastreados",
    tracked_slice: "rastreado",
    compliance_met: "Conforme · {pct}",
    compliance_unmet: "Não conforme · {pct}",
    compliance_score: "conformidade {pct}",
    tracked_state_line: "Estado rastreado: {states}",
    tracked_states_line: "Estados rastreados: {states}",
    compliance_target: "Limite de conformidade ≥ {threshold}%",
    compliance: "Conformidade",
    column_frame: "Período",
    column_duration: "Duração",
    slice_no_data: "Sem dados",
    slice_untracked: "outros",
    more_states_one: "… mais {count}",
    more_states_many: "… mais {count}",
    more_states_other: "… mais {count}",
    editor_tracker: "Rastreador",
    editor_tracker_not_found: "{id} (não encontrado)",
    editor_no_trackers: "Nenhum rastreador do Entity State Tracker encontrado. Comece por adicionar um em Definições → Dispositivos e Serviços.",
    editor_tracker_hint: "Escolha o rastreador a mostrar — o cartão encontra todos os seus períodos automaticamente.",
    editor_chart: "Gráfico",
    editor_chart_bars: "Barras (uma linha por período)",
    editor_chart_pie: "Circular (um anel por período)",
    editor_chart_table: "Tabela (estados agrupados por período)",
    editor_frames: "Períodos",
    editor_frames_hint: "Que períodos mostrar (o gráfico circular desenha um anel para cada). Nenhum selecionado = todos os períodos.",
    editor_compliance_pie: "Mostrar indicador de conformidade",
    editor_compliance_pie_hint: "Adiciona um indicador da pontuação de conformidade (verde quando o limite é atingido, vermelho quando não) ao lado do gráfico circular de estados.",
    editor_group_members: "Mostrar membros do grupo",
    editor_group_members_hint: "A entidade rastreada é um grupo — lista os seus membros com o respetivo estado atual por baixo do gráfico. Mostra apenas os estados atuais, não o histórico rastreado.",
    editor_show_states: "Mostrar detalhe por estado",
    editor_show_states_hint: "Adiciona uma tabela por estado por baixo do total de cada período. Desativado por predefinição — a tabela mostra apenas os totais dos períodos.",
    editor_limit_states: "Limitar a 5 estados por período",
    editor_limit_states_hint: "Mostra os 5 estados principais de cada período; os restantes agrupam-se numa linha «… mais N» com a sua % combinada.",
    editor_title: "Título (opcional)",
    editor_title_placeholder: "Por predefinição, o nome do rastreador",
  },
  ro: {
    card_description: "Timp în stare și tranziții pe interval de timp — bare, diagramă circulară sau tabel.",
    error_no_tracker_id: "Trebuie să definești un 'tracker_id' în configurația cardului.",
    error_unknown_chart: "Tip de diagramă necunoscut '{chart}' (folosește bars|pie|table).",
    not_configured: "Cardul nu este configurat.",
    no_sensors: "Nu s-au găsit senzori Entity State Tracker pentru acest urmăritor.",
    sensors_unavailable: "Senzorii acestui urmăritor nu sunt disponibili momentan.",
    no_frames_match: "Niciun interval de timp nu corespunde filtrului configurat.",
    members_heading: "Membri · stare live",
    entity_unavailable: "indisponibil",
    state_unknown: "necunoscut",
    tracking_unavailable: "Urmărire: {name} · indisponibil",
    tracking_now: "Urmărire: {name} · acum {state}",
    since_time: "de la {time}",
    changed_min_ago_one: "schimbat acum {n} min",
    changed_min_ago_few: "schimbat acum {n} min",
    changed_min_ago_other: "schimbat acum {n} min",
    changed_h_ago_one: "schimbat acum {n} oră",
    changed_h_ago_few: "schimbat acum {n} ore",
    changed_h_ago_other: "schimbat acum {n} de ore",
    changed_d_ago_one: "schimbat acum {n} zi",
    changed_d_ago_few: "schimbat acum {n} zile",
    changed_d_ago_other: "schimbat acum {n} de zile",
    data_since: "de la {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} z",
    visits_one: "{count} vizită",
    visits_few: "{count} vizite",
    visits_other: "{count} de vizite",
    tooltip_avg: "în medie {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "în medie {duration} per vizită",
    tracked_states_group: "stări urmărite",
    tracked_slice: "urmărite",
    compliance_met: "Conform · {pct}",
    compliance_unmet: "Neconform · {pct}",
    compliance_score: "conformitate {pct}",
    tracked_state_line: "Stare urmărită: {states}",
    tracked_states_line: "Stări urmărite: {states}",
    compliance_target: "Țintă de conformitate ≥ {threshold}%",
    compliance: "Conformitate",
    column_frame: "Interval",
    column_duration: "Durată",
    slice_no_data: "Fără date",
    slice_untracked: "altele",
    more_states_one: "… încă {count}",
    more_states_few: "… încă {count}",
    more_states_other: "… încă {count}",
    editor_tracker: "Urmăritor",
    editor_tracker_not_found: "{id} (negăsit)",
    editor_no_trackers: "Nu s-au găsit urmăritoare Entity State Tracker. Adaugă unul mai întâi din Setări → Dispozitive și servicii.",
    editor_tracker_hint: "Alege urmăritorul de afișat — cardul îi găsește automat toate intervalele de timp.",
    editor_chart: "Diagramă",
    editor_chart_bars: "Bare (un rând per interval)",
    editor_chart_pie: "Circulară (un inel per interval)",
    editor_chart_table: "Tabel (stări grupate pe interval)",
    editor_frames: "Intervale de timp",
    editor_frames_hint: "Ce intervale să fie afișate (diagrama circulară desenează câte un inel pentru fiecare). Nimic bifat = toate intervalele.",
    editor_compliance_pie: "Afișează indicatorul de conformitate",
    editor_compliance_pie_hint: "Adaugă un indicator al scorului de conformitate (verde când ținta este atinsă, roșu când nu) lângă diagrama circulară a stărilor.",
    editor_group_members: "Afișează membrii grupului",
    editor_group_members_hint: "Entitatea urmărită este un grup — afișează membrii săi cu starea lor live curentă sub diagramă. Afișează doar stările live, nu istoricul urmărit.",
    editor_show_states: "Afișează defalcarea pe stări",
    editor_show_states_hint: "Adaugă un tabel pe stări sub totalul fiecărui interval. Dezactivat implicit — tabelul afișează doar totalurile intervalelor.",
    editor_limit_states: "Limitează la 5 stări per interval",
    editor_limit_states_hint: "Afișează primele 5 stări din fiecare interval; restul sunt grupate într-un rând „… încă N” cu procentul lor cumulat.",
    editor_title: "Titlu (opțional)",
    editor_title_placeholder: "Implicit, numele urmăritorului",
  },
  ru: {
    card_description: "Время в состояниях и переходы по интервалам — полосы, круговая диаграмма или таблица.",
    error_no_tracker_id: "В конфигурации карточки необходимо указать «tracker_id».",
    error_unknown_chart: "Неизвестный тип диаграммы «{chart}» (используйте bars|pie|table).",
    not_configured: "Карточка не настроена.",
    no_sensors: "Для этого трекера не найдено датчиков Entity State Tracker.",
    sensors_unavailable: "Датчики этого трекера сейчас недоступны.",
    no_frames_match: "Ни один интервал не соответствует настроенному фильтру.",
    members_heading: "Участники · текущее состояние",
    entity_unavailable: "недоступно",
    state_unknown: "неизвестно",
    tracking_unavailable: "Отслеживается: {name} · недоступно",
    tracking_now: "Отслеживается: {name} · сейчас {state}",
    since_time: "с {time}",
    changed_min_ago_one: "изменено {n} мин назад",
    changed_min_ago_few: "изменено {n} мин назад",
    changed_min_ago_many: "изменено {n} мин назад",
    changed_min_ago_other: "изменено {n} мин назад",
    changed_h_ago_one: "изменено {n} ч назад",
    changed_h_ago_few: "изменено {n} ч назад",
    changed_h_ago_many: "изменено {n} ч назад",
    changed_h_ago_other: "изменено {n} ч назад",
    changed_d_ago_one: "изменено {n} дн. назад",
    changed_d_ago_few: "изменено {n} дн. назад",
    changed_d_ago_many: "изменено {n} дн. назад",
    changed_d_ago_other: "изменено {n} дн. назад",
    data_since: "с {date}",
    duration_s: "{n} с",
    duration_min: "{n} мин",
    duration_h: "{n} ч",
    duration_d: "{n} д",
    visits_one: "{count} раз",
    visits_few: "{count} раза",
    visits_many: "{count} раз",
    visits_other: "{count} раза",
    tooltip_avg: "в ср. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "в среднем {duration} за раз",
    tracked_states_group: "отслеживаемые состояния",
    tracked_slice: "отслеживаемое",
    compliance_met: "Соответствует · {pct}",
    compliance_unmet: "Не соответствует · {pct}",
    compliance_score: "соответствие {pct}",
    tracked_state_line: "Отслеживаемое состояние: {states}",
    tracked_states_line: "Отслеживаемые состояния: {states}",
    compliance_target: "Цель соответствия ≥ {threshold}%",
    compliance: "Соответствие",
    column_frame: "Интервал",
    column_duration: "Длительность",
    slice_no_data: "Нет данных",
    slice_untracked: "другое",
    more_states_one: "… ещё {count}",
    more_states_few: "… ещё {count}",
    more_states_many: "… ещё {count}",
    more_states_other: "… ещё {count}",
    editor_tracker: "Трекер",
    editor_tracker_not_found: "{id} (не найден)",
    editor_no_trackers: "Трекеры Entity State Tracker не найдены. Сначала добавьте трекер в разделе «Настройки → Устройства и службы».",
    editor_tracker_hint: "Выберите трекер для отображения — карточка сама найдёт все его интервалы.",
    editor_chart: "Диаграмма",
    editor_chart_bars: "Полосы (по строке на интервал)",
    editor_chart_pie: "Круговая (по кольцу на интервал)",
    editor_chart_table: "Таблица (состояния по интервалам)",
    editor_frames: "Интервалы",
    editor_frames_hint: "Какие интервалы показывать (круговая диаграмма рисует кольцо для каждого). Ничего не выбрано — все интервалы.",
    editor_compliance_pie: "Показывать индикатор соответствия",
    editor_compliance_pie_hint: "Добавляет рядом с круговой диаграммой состояний индикатор оценки соответствия (зелёный, если цель достигнута, красный — если нет).",
    editor_group_members: "Показывать участников группы",
    editor_group_members_hint: "Отслеживаемый объект — группа: под диаграммой выводится список её участников с их текущим состоянием. Показываются только текущие состояния, без отслеживаемой истории.",
    editor_show_states: "Показывать разбивку по состояниям",
    editor_show_states_hint: "Добавляет таблицу по состояниям под итогом каждого интервала. По умолчанию выключено — таблица показывает только итоги интервалов.",
    editor_limit_states: "Не более 5 состояний на интервал",
    editor_limit_states_hint: "Показывает 5 главных состояний каждого интервала; остальные сворачиваются в строку «… ещё N» с их суммарным %.",
    editor_title: "Заголовок (необязательно)",
    editor_title_placeholder: "По умолчанию — имя трекера",
  },
  sk: {
    card_description: "Čas v stavoch a metriky prechodov podľa období — pruhy, koláč alebo tabuľka.",
    error_no_tracker_id: "V konfigurácii karty musíte definovať 'tracker_id'.",
    error_unknown_chart: "Neznámy typ grafu '{chart}' (použite bars|pie|table).",
    not_configured: "Karta nie je nakonfigurovaná.",
    no_sensors: "Pre tento sledovač sa nenašli žiadne senzory Entity State Tracker.",
    sensors_unavailable: "Senzory tohto sledovača sú momentálne nedostupné.",
    no_frames_match: "Nakonfigurovanému filtru nezodpovedajú žiadne obdobia.",
    members_heading: "Členovia · aktuálny stav",
    entity_unavailable: "nedostupné",
    state_unknown: "neznámy",
    tracking_unavailable: "Sledovanie: {name} · nedostupné",
    tracking_now: "Sledovanie: {name} · teraz {state}",
    since_time: "od {time}",
    changed_min_ago_one: "zmena pred {n} min",
    changed_min_ago_few: "zmena pred {n} min",
    changed_min_ago_many: "zmena pred {n} min",
    changed_min_ago_other: "zmena pred {n} min",
    changed_h_ago_one: "zmena pred {n} h",
    changed_h_ago_few: "zmena pred {n} h",
    changed_h_ago_many: "zmena pred {n} h",
    changed_h_ago_other: "zmena pred {n} h",
    changed_d_ago_one: "zmena pred {n} d",
    changed_d_ago_few: "zmena pred {n} d",
    changed_d_ago_many: "zmena pred {n} d",
    changed_d_ago_other: "zmena pred {n} d",
    data_since: "od {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} návšteva",
    visits_few: "{count} návštevy",
    visits_many: "{count} návštevy",
    visits_other: "{count} návštev",
    tooltip_avg: "priem. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "priem. {duration} na návštevu",
    tracked_states_group: "sledované stavy",
    tracked_slice: "sledované",
    compliance_met: "V zhode · {pct}",
    compliance_unmet: "Mimo zhody · {pct}",
    compliance_score: "zhoda {pct}",
    tracked_state_line: "Sledovaný stav: {states}",
    tracked_states_line: "Sledované stavy: {states}",
    compliance_target: "Cieľ zhody ≥ {threshold}%",
    compliance: "Zhoda",
    column_frame: "Obdobie",
    column_duration: "Trvanie",
    slice_no_data: "Bez údajov",
    slice_untracked: "ostatné",
    more_states_one: "… {count} ďalší",
    more_states_few: "… {count} ďalšie",
    more_states_many: "… {count} ďalšieho",
    more_states_other: "… {count} ďalších",
    editor_tracker: "Sledovač",
    editor_tracker_not_found: "{id} (nenájdený)",
    editor_no_trackers: "Nenašli sa žiadne sledovače Entity State Tracker. Najprv nejaký pridajte cez Nastavenia → Zariadenia a služby.",
    editor_tracker_hint: "Vyberte sledovač na zobrazenie — karta automaticky nájde všetky jeho obdobia.",
    editor_chart: "Graf",
    editor_chart_bars: "Pruhy (jeden riadok na obdobie)",
    editor_chart_pie: "Koláč (jeden prstenec na obdobie)",
    editor_chart_table: "Tabuľka (stavy zoskupené podľa obdobia)",
    editor_frames: "Obdobia",
    editor_frames_hint: "Ktoré obdobia zobraziť (koláč nakreslí pre každé jeden prstenec). Nič nezačiarknuté = všetky obdobia.",
    editor_compliance_pie: "Zobraziť ukazovateľ zhody",
    editor_compliance_pie_hint: "Pridá vedľa koláča stavov ukazovateľ skóre zhody (zelený pri splnenom cieli, inak červený).",
    editor_group_members: "Zobraziť členov skupiny",
    editor_group_members_hint: "Sledovaná entita je skupina — pod grafom sa zobrazia jej členovia s ich aktuálnym stavom. Zobrazujú sa iba aktuálne stavy, nie sledovaná história.",
    editor_show_states: "Zobraziť rozpad podľa stavov",
    editor_show_states_hint: "Pod súčtom každého obdobia pridá tabuľku po stavoch. Predvolene vypnuté — tabuľka zobrazuje iba súčty období.",
    editor_limit_states: "Obmedziť na 5 stavov na obdobie",
    editor_limit_states_hint: "Zobrazí 5 najväčších stavov v každom období; ostatné sa zlúčia do riadku „… N ďalších“ s ich súhrnným %.",
    editor_title: "Názov (voliteľné)",
    editor_title_placeholder: "Predvolene názov sledovača",
  },
  sv: {
    card_description: "Tid i tillstånd och övergångsstatistik per tidsperiod — staplar, cirkeldiagram eller tabell.",
    error_no_tracker_id: "Du måste ange ett 'tracker_id' i kortets konfiguration.",
    error_unknown_chart: "Okänd diagramtyp '{chart}' (använd bars|pie|table).",
    not_configured: "Kortet är inte konfigurerat.",
    no_sensors: "Inga Entity State Tracker-sensorer hittades för den här spåraren.",
    sensors_unavailable: "Den här spårarens sensorer är inte tillgängliga just nu.",
    no_frames_match: "Inga tidsperioder matchar det konfigurerade filtret.",
    members_heading: "Medlemmar · aktuellt tillstånd",
    entity_unavailable: "otillgänglig",
    state_unknown: "okänd",
    tracking_unavailable: "Spårar: {name} · otillgänglig",
    tracking_now: "Spårar: {name} · nu {state}",
    since_time: "sedan {time}",
    changed_min_ago_one: "ändrades för {n} min sedan",
    changed_min_ago_other: "ändrades för {n} min sedan",
    changed_h_ago_one: "ändrades för {n} tim sedan",
    changed_h_ago_other: "ändrades för {n} tim sedan",
    changed_d_ago_one: "ändrades för {n} d sedan",
    changed_d_ago_other: "ändrades för {n} d sedan",
    data_since: "sedan {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} tim",
    duration_d: "{n} d",
    visits_one: "{count} besök",
    visits_other: "{count} besök",
    tooltip_avg: "snitt {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "snitt {duration} per besök",
    tracked_states_group: "spårade tillstånd",
    tracked_slice: "spårat",
    compliance_met: "Efterlevande · {pct}",
    compliance_unmet: "Ej efterlevande · {pct}",
    compliance_score: "efterlevnad {pct}",
    tracked_state_line: "Spårat tillstånd: {states}",
    tracked_states_line: "Spårade tillstånd: {states}",
    compliance_target: "Efterlevnadsmål ≥ {threshold}%",
    compliance: "Efterlevnad",
    column_frame: "Period",
    column_duration: "Varaktighet",
    slice_no_data: "Ingen data",
    slice_untracked: "övrigt",
    more_states_one: "… {count} till",
    more_states_other: "… {count} till",
    editor_tracker: "Spårare",
    editor_tracker_not_found: "{id} (hittades inte)",
    editor_no_trackers: "Inga Entity State Tracker-spårare hittades. Lägg först till en via Inställningar → Enheter och tjänster.",
    editor_tracker_hint: "Välj spåraren som ska visas — kortet hittar alla dess tidsperioder automatiskt.",
    editor_chart: "Diagram",
    editor_chart_bars: "Staplar (en rad per period)",
    editor_chart_pie: "Cirkeldiagram (en ring per period)",
    editor_chart_table: "Tabell (tillstånd grupperade per period)",
    editor_frames: "Tidsperioder",
    editor_frames_hint: "Vilka tidsperioder som ska visas (cirkeldiagrammet ritar en ring för varje). Ingen markerad = alla perioder.",
    editor_compliance_pie: "Visa efterlevnadsmätare",
    editor_compliance_pie_hint: "Lägger till en mätare för efterlevnadspoängen (grön när målet uppnås, röd annars) bredvid tillståndscirkeln.",
    editor_group_members: "Visa gruppmedlemmar",
    editor_group_members_hint: "Den spårade entiteten är en grupp — visa dess medlemmar med deras aktuella tillstånd under diagrammet. Visar endast aktuella tillstånd, inte spårad historik.",
    editor_show_states: "Visa uppdelning per tillstånd",
    editor_show_states_hint: "Lägger till en tabell per tillstånd under varje periods summa. Av som standard — tabellen visar då bara periodsummor.",
    editor_limit_states: "Begränsa till 5 tillstånd per period",
    editor_limit_states_hint: "Visar de 5 vanligaste tillstånden i varje period; resten slås ihop till en rad ”… N till” med sin sammanlagda %.",
    editor_title: "Titel (valfritt)",
    editor_title_placeholder: "Spårarens namn används som standard",
  },
  tr: {
    card_description: "Zaman aralığına göre durumda kalma süresi ve geçiş ölçümleri — çubuk, pasta veya tablo.",
    error_no_tracker_id: "Kart yapılandırmasında bir 'tracker_id' tanımlamalısınız.",
    error_unknown_chart: "Bilinmeyen grafik türü '{chart}' (bars|pie|table kullanın).",
    not_configured: "Kart yapılandırılmamış.",
    no_sensors: "Bu izleyici için Entity State Tracker sensörü bulunamadı.",
    sensors_unavailable: "Bu izleyicinin sensörleri şu anda kullanılamıyor.",
    no_frames_match: "Yapılandırılan filtreyle eşleşen zaman aralığı yok.",
    members_heading: "Üyeler · canlı durum",
    entity_unavailable: "kullanılamıyor",
    state_unknown: "bilinmiyor",
    tracking_unavailable: "İzlenen: {name} · kullanılamıyor",
    tracking_now: "İzlenen: {name} · şu an {state}",
    since_time: "{time} itibarıyla",
    changed_min_ago_one: "{n} dk önce değişti",
    changed_min_ago_other: "{n} dk önce değişti",
    changed_h_ago_one: "{n} sa önce değişti",
    changed_h_ago_other: "{n} sa önce değişti",
    changed_d_ago_one: "{n} gün önce değişti",
    changed_d_ago_other: "{n} gün önce değişti",
    data_since: "{date} itibarıyla",
    duration_s: "{n} sn",
    duration_min: "{n} dk",
    duration_h: "{n} sa",
    duration_d: "{n} gün",
    visits_one: "{count} ziyaret",
    visits_other: "{count} ziyaret",
    tooltip_avg: "ort. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "ziyaret başına ort. {duration}",
    tracked_states_group: "izlenen durumlar",
    tracked_slice: "izlenen",
    compliance_met: "Uyumlu · {pct}",
    compliance_unmet: "Uyumsuz · {pct}",
    compliance_score: "uyumluluk {pct}",
    tracked_state_line: "İzlenen durum: {states}",
    tracked_states_line: "İzlenen durumlar: {states}",
    compliance_target: "Uyumluluk hedefi ≥ {threshold}%",
    compliance: "Uyumluluk",
    column_frame: "Aralık",
    column_duration: "Süre",
    slice_no_data: "Veri yok",
    slice_untracked: "diğer",
    more_states_one: "… {count} daha",
    more_states_other: "… {count} daha",
    editor_tracker: "İzleyici",
    editor_tracker_not_found: "{id} (bulunamadı)",
    editor_no_trackers: "Entity State Tracker izleyicisi bulunamadı. Önce Ayarlar → Cihazlar ve Hizmetler üzerinden bir tane ekleyin.",
    editor_tracker_hint: "Gösterilecek izleyiciyi seçin — kart tüm zaman aralıklarını otomatik olarak bulur.",
    editor_chart: "Grafik",
    editor_chart_bars: "Çubuklar (aralık başına bir satır)",
    editor_chart_pie: "Pasta (aralık başına bir halka)",
    editor_chart_table: "Tablo (aralığa göre gruplanmış durumlar)",
    editor_frames: "Zaman aralıkları",
    editor_frames_hint: "Gösterilecek aralıklar (pasta her biri için bir halka çizer). Hiçbiri işaretlenmezse tüm aralıklar gösterilir.",
    editor_compliance_pie: "Uyumluluk göstergesini göster",
    editor_compliance_pie_hint: "Durum pastasının yanına bir uyumluluk puanı göstergesi ekler (hedefe ulaşıldığında yeşil, ulaşılmadığında kırmızı).",
    editor_group_members: "Grup üyelerini göster",
    editor_group_members_hint: "İzlenen varlık bir grup — üyeleri güncel canlı durumlarıyla grafiğin altında listelenir. Yalnızca canlı durumları gösterir, izlenen geçmişi değil.",
    editor_show_states: "Durum bazında dökümü göster",
    editor_show_states_hint: "Her aralığın toplamının altına durum bazında bir tablo ekler. Varsayılan olarak kapalı — tablo yalnızca aralık toplamlarını gösterir.",
    editor_limit_states: "Aralık başına 5 durumla sınırla",
    editor_limit_states_hint: "Her aralıkta ilk 5 durumu gösterir; geri kalanlar toplam yüzdeleriyle birlikte “… N daha” satırında birleşir.",
    editor_title: "Başlık (isteğe bağlı)",
    editor_title_placeholder: "Varsayılan olarak izleyicinin adı kullanılır",
  },
  uk: {
    card_description: "Час у станах і переходи для кожного проміжку — смуги, кругова діаграма або таблиця.",
    error_no_tracker_id: "У конфігурації картки потрібно вказати 'tracker_id'.",
    error_unknown_chart: "Невідомий тип діаграми '{chart}' (використовуйте bars|pie|table).",
    not_configured: "Картку не налаштовано.",
    no_sensors: "Для цього трекера не знайдено датчиків Entity State Tracker.",
    sensors_unavailable: "Датчики цього трекера зараз недоступні.",
    no_frames_match: "Жоден проміжок не відповідає заданому фільтру.",
    members_heading: "Учасники · поточний стан",
    entity_unavailable: "недоступно",
    state_unknown: "невідомо",
    tracking_unavailable: "Відстеження: {name} · недоступно",
    tracking_now: "Відстеження: {name} · зараз {state}",
    since_time: "з {time}",
    changed_min_ago_one: "змінено {n} хв тому",
    changed_min_ago_few: "змінено {n} хв тому",
    changed_min_ago_many: "змінено {n} хв тому",
    changed_min_ago_other: "змінено {n} хв тому",
    changed_h_ago_one: "змінено {n} год тому",
    changed_h_ago_few: "змінено {n} год тому",
    changed_h_ago_many: "змінено {n} год тому",
    changed_h_ago_other: "змінено {n} год тому",
    changed_d_ago_one: "змінено {n} день тому",
    changed_d_ago_few: "змінено {n} дні тому",
    changed_d_ago_many: "змінено {n} днів тому",
    changed_d_ago_other: "змінено {n} дня тому",
    data_since: "дані з {date}",
    duration_s: "{n} с",
    duration_min: "{n} хв",
    duration_h: "{n} год",
    duration_d: "{n} д",
    visits_one: "{count} візит",
    visits_few: "{count} візити",
    visits_many: "{count} візитів",
    visits_other: "{count} візиту",
    tooltip_avg: "сер. {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "сер. {duration} на візит",
    tracked_states_group: "відстежувані стани",
    tracked_slice: "відстежувані",
    compliance_met: "Відповідає · {pct}",
    compliance_unmet: "Не відповідає · {pct}",
    compliance_score: "відповідність {pct}",
    tracked_state_line: "Відстежуваний стан: {states}",
    tracked_states_line: "Відстежувані стани: {states}",
    compliance_target: "Ціль відповідності ≥ {threshold}%",
    compliance: "Відповідність",
    column_frame: "Проміжок",
    column_duration: "Тривалість",
    slice_no_data: "Немає даних",
    slice_untracked: "інше",
    more_states_one: "… ще {count}",
    more_states_few: "… ще {count}",
    more_states_many: "… ще {count}",
    more_states_other: "… ще {count}",
    editor_tracker: "Трекер",
    editor_tracker_not_found: "{id} (не знайдено)",
    editor_no_trackers: "Трекерів Entity State Tracker не знайдено. Спершу додайте трекер у розділі Налаштування → Пристрої та служби.",
    editor_tracker_hint: "Виберіть трекер для показу — картка автоматично знайде всі його проміжки.",
    editor_chart: "Діаграма",
    editor_chart_bars: "Смуги (рядок на кожен проміжок)",
    editor_chart_pie: "Кругова (кільце на кожен проміжок)",
    editor_chart_table: "Таблиця (стани за проміжками)",
    editor_frames: "Проміжки",
    editor_frames_hint: "Які проміжки показувати (кругова діаграма малює кільце для кожного). Нічого не вибрано — показуються всі.",
    editor_compliance_pie: "Показувати індикатор відповідності",
    editor_compliance_pie_hint: "Додає індикатор оцінки відповідності (зелений, коли ціль досягнуто, червоний — коли ні) поруч із круговою діаграмою станів.",
    editor_group_members: "Показувати учасників групи",
    editor_group_members_hint: "Відстежувана сутність — група: під діаграмою буде список її учасників із їхнім поточним станом. Показуються лише поточні стани, а не відстежувана історія.",
    editor_show_states: "Показувати розподіл за станами",
    editor_show_states_hint: "Додає таблицю станів під підсумком кожного проміжку. За замовчуванням вимкнено — таблиця показує лише підсумки проміжків.",
    editor_limit_states: "Не більше 5 станів на проміжок",
    editor_limit_states_hint: "Показує 5 найбільших станів у кожному проміжку; решта згортається в рядок «… ще N» із їхнім сумарним %.",
    editor_title: "Заголовок (необов'язково)",
    editor_title_placeholder: "За замовчуванням — назва трекера",
  },
  "zh-Hans": {
    card_description: "按时间范围显示状态时长与切换指标——条形图、饼图或表格。",
    error_no_tracker_id: "必须在卡片配置中定义 'tracker_id'。",
    error_unknown_chart: "未知图表类型 '{chart}'（请使用 bars|pie|table）。",
    not_configured: "卡片尚未配置。",
    no_sensors: "未找到此跟踪器的 Entity State Tracker 传感器。",
    sensors_unavailable: "此跟踪器的传感器当前不可用。",
    no_frames_match: "没有符合所配置筛选条件的时间范围。",
    members_heading: "成员 · 实时状态",
    entity_unavailable: "不可用",
    state_unknown: "未知",
    tracking_unavailable: "跟踪：{name} · 不可用",
    tracking_now: "跟踪：{name} · 当前 {state}",
    since_time: "自 {time} 起",
    changed_min_ago_other: "{n} 分钟前变化",
    changed_h_ago_other: "{n} 小时前变化",
    changed_d_ago_other: "{n} 天前变化",
    data_since: "数据始于 {date}",
    duration_s: "{n} 秒",
    duration_min: "{n} 分钟",
    duration_h: "{n} 小时",
    duration_d: "{n} 天",
    visits_other: "{count} 次",
    tooltip_avg: "平均 {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "每次平均 {duration}",
    tracked_states_group: "被跟踪的状态",
    tracked_slice: "已跟踪",
    compliance_met: "合规 · {pct}",
    compliance_unmet: "不合规 · {pct}",
    compliance_score: "合规率 {pct}",
    tracked_state_line: "被跟踪的状态：{states}",
    tracked_states_line: "被跟踪的状态：{states}",
    compliance_target: "合规目标 ≥ {threshold}%",
    compliance: "合规率",
    column_frame: "时间范围",
    column_duration: "时长",
    slice_no_data: "无数据",
    slice_untracked: "其他",
    more_states_other: "… 还有 {count} 个",
    editor_tracker: "跟踪器",
    editor_tracker_not_found: "{id}（未找到）",
    editor_no_trackers: "未找到 Entity State Tracker 跟踪器。请先通过“设置 → 设备与服务”添加一个。",
    editor_tracker_hint: "选择要显示的跟踪器——卡片会自动找到其所有时间范围。",
    editor_chart: "图表",
    editor_chart_bars: "条形图（每个时间范围一行）",
    editor_chart_pie: "饼图（每个时间范围一个环形图）",
    editor_chart_table: "表格（按时间范围分组状态）",
    editor_frames: "时间范围",
    editor_frames_hint: "要显示哪些时间范围（饼图为每个范围各绘制一个环形图）。均不勾选则显示全部时间范围。",
    editor_compliance_pie: "显示合规仪表",
    editor_compliance_pie_hint: "在状态饼图旁添加合规评分仪表（达到目标时为绿色，未达到时为红色）。",
    editor_group_members: "显示分组成员",
    editor_group_members_hint: "被跟踪的实体是一个分组——在图表下方列出其成员及当前实时状态。仅显示实时状态，不显示跟踪历史。",
    editor_show_states: "显示各状态明细",
    editor_show_states_hint: "在每个时间范围的总计下添加按状态的表格。默认关闭——表格仅显示各时间范围的总计。",
    editor_limit_states: "每个时间范围最多显示 5 个状态",
    editor_limit_states_hint: "显示每个时间范围中排名前 5 的状态；其余状态合并为一行“… 还有 N 个”，并显示其合计百分比。",
    editor_title: "标题（可选）",
    editor_title_placeholder: "默认使用跟踪器名称",
  },
  "zh-Hant": {
    card_description: "各時間範圍的狀態時長與轉換指標——長條圖、圓餅圖或表格。",
    error_no_tracker_id: "必須在卡片設定中定義「tracker_id」。",
    error_unknown_chart: "未知的圖表類型「{chart}」（請使用 bars|pie|table）。",
    not_configured: "卡片尚未設定。",
    no_sensors: "找不到此追蹤器的 Entity State Tracker 感測器。",
    sensors_unavailable: "此追蹤器的感測器目前無法使用。",
    no_frames_match: "沒有符合所設篩選條件的時間範圍。",
    members_heading: "成員 · 即時狀態",
    entity_unavailable: "不可用",
    state_unknown: "未知",
    tracking_unavailable: "追蹤：{name} · 不可用",
    tracking_now: "追蹤：{name} · 目前為 {state}",
    since_time: "自 {time} 起",
    changed_min_ago_other: "{n} 分鐘前變更",
    changed_h_ago_other: "{n} 小時前變更",
    changed_d_ago_other: "{n} 天前變更",
    data_since: "資料自 {date} 起",
    duration_s: "{n} 秒",
    duration_min: "{n} 分鐘",
    duration_h: "{n} 小時",
    duration_d: "{n} 天",
    visits_other: "{count} 次",
    tooltip_avg: "平均 {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "每次平均 {duration}",
    tracked_states_group: "被追蹤的狀態",
    tracked_slice: "已追蹤",
    compliance_met: "合規 · {pct}",
    compliance_unmet: "不合規 · {pct}",
    compliance_score: "合規度 {pct}",
    tracked_state_line: "被追蹤的狀態：{states}",
    tracked_states_line: "被追蹤的狀態：{states}",
    compliance_target: "合規目標 ≥ {threshold}%",
    compliance: "合規度",
    column_frame: "時間範圍",
    column_duration: "時長",
    slice_no_data: "無資料",
    slice_untracked: "其他",
    more_states_other: "… 還有 {count} 個",
    editor_tracker: "追蹤器",
    editor_tracker_not_found: "{id}（找不到）",
    editor_no_trackers: "找不到 Entity State Tracker 追蹤器。請先透過「設定 → 裝置與服務」新增一個。",
    editor_tracker_hint: "選擇要顯示的追蹤器——卡片會自動找出它的所有時間範圍。",
    editor_chart: "圖表",
    editor_chart_bars: "長條圖（每個時間範圍一列）",
    editor_chart_pie: "圓餅圖（每個時間範圍一個環形圖）",
    editor_chart_table: "表格（依時間範圍分組狀態）",
    editor_frames: "時間範圍",
    editor_frames_hint: "要顯示哪些時間範圍（圓餅圖會為每個範圍各繪製一個環形圖）。全部未勾選 = 顯示所有範圍。",
    editor_compliance_pie: "顯示合規儀表",
    editor_compliance_pie_hint: "在狀態圓餅圖旁新增合規評分儀表（達成目標時為綠色，未達成時為紅色）。",
    editor_group_members: "顯示群組成員",
    editor_group_members_hint: "被追蹤的實體是群組——在圖表下方列出其成員及各自目前的即時狀態。僅顯示即時狀態，不含追蹤歷史。",
    editor_show_states: "顯示各狀態明細",
    editor_show_states_hint: "在每個時間範圍的總計下方新增各狀態表格。預設關閉——表格僅顯示各時間範圍的總計。",
    editor_limit_states: "每個時間範圍最多 5 個狀態",
    editor_limit_states_hint: "顯示每個時間範圍中前 5 個狀態；其餘的會合併為一列「… 還有 N 個」，並顯示其合計百分比。",
    editor_title: "標題（選填）",
    editor_title_placeholder: "預設為追蹤器名稱",
  },
};

// The user's HA language tag, or undefined (Intl then uses the browser's).
function haLanguage(hass) {
  return hass?.locale?.language || hass?.language || undefined;
}

// HA's root element hass, for code that runs before hass is handed to the card
// (module load, setConfig).
function rootHass() {
  return globalThis.document?.querySelector?.("home-assistant")?.hass;
}

// The CARD_STRINGS locale for the user's HA language: exact tag ("pt-BR",
// "zh-Hans"), then its base ("pt"), then Chinese script (zh-TW/zh-HK/zh-MO →
// zh-Hant, any other zh → zh-Hans), then English.
function cardLocale(hass) {
  const lang = haLanguage(hass) || "en";
  const base = lang.split("-")[0];
  const zh = /^zh-(hant|tw|hk|mo)\b/i.test(lang) ? "zh-Hant" : "zh-Hans";
  if (CARD_STRINGS[lang]) return lang;
  if (CARD_STRINGS[base]) return base;
  if (base === "zh" && CARD_STRINGS[zh]) return zh;
  // Norwegian: HA ships Bokmål as "nb"; "nn" (Nynorsk) and bare "no" read it.
  if ((base === "nn" || base === "no") && CARD_STRINGS.nb) return "nb";
  return "en";
}

function cardStrings(hass) {
  return CARD_STRINGS[cardLocale(hass)];
}

// Translate `key`, filling `{name}` placeholders from `vars`. A placeholder
// filled with a Lit template (a clickable name) makes the result an array of
// parts, which Lit renders in order; otherwise it is a plain string.
export function t(hass, key, vars) {
  const text = cardStrings(hass)[key] ?? CARD_STRINGS.en[key] ?? key;
  if (!vars) return text;
  const parts = text
    .split(/\{(\w+)\}/)
    .map((p, i) => (i % 2 ? vars[p] ?? `{${p}}` : p));
  return parts.some((p) => typeof p === "object") ? parts : parts.join("");
}

// Plural form of family `base` for `count`: `<base>_<category>` by the
// locale's CLDR rules (Intl.PluralRules), else `<base>_other`.
export function tn(hass, base, count, vars) {
  const locale = cardLocale(hass);
  const key = `${base}_${new Intl.PluralRules(locale).select(count)}`;
  return t(hass, key in CARD_STRINGS[locale] ? key : `${base}_other`, vars);
}

console.info(
  `%c ENTITY-STATE-TRACKER-CARD %c v${CARD_VERSION} %c — github.com/italo-lombardi `,
  "color: white; background: #7e57c2; font-weight: bold; padding: 2px 6px; border-radius: 3px 0 0 3px;",
  "color: #7e57c2; background: #ede7f6; font-weight: bold; padding: 2px 6px;",
  "color: #9e9e9e; background: #ede7f6; padding: 2px 6px; border-radius: 0 3px 3px 0;"
);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "entity-state-tracker-card",
  name: "Entity State Tracker Card",
  // No hass is handed to a card at load; read HA's root element if it is up.
  description: t(rootHass(), "card_description"),
  preview: true,
  documentationURL:
    "https://github.com/italo-lombardi/Home-Assistant-EntityStateTracker",
});

// Canonical no-build LitElement bootstrap — matches the Entity Availability card
// and thomasloven/lovelace-card-tools. home-assistant-main / hui-view are in
// HA's initial bundle, so they're always defined before card JS runs.
const LitElement = Object.getPrototypeOf(
  customElements.get("home-assistant-main") || customElements.get("hui-view")
);
const html = LitElement.prototype.html;
const nothing = LitElement.prototype.nothing ?? "";
const css =
  LitElement.prototype.css ||
  (() => {
    class CSSResult {
      constructor(cssText) {
        this.cssText = cssText;
        this._styleSheet = null;
      }
      get styleSheet() {
        if (this._styleSheet === null && window.CSSStyleSheet) {
          try {
            this._styleSheet = new CSSStyleSheet();
            this._styleSheet.replaceSync(this.cssText);
          } catch (e) {
            this._styleSheet = null;
          }
        }
        return this._styleSheet;
      }
      toString() {
        return this.cssText;
      }
    }
    return (strings, ...values) =>
      new CSSResult(
        strings.reduce(
          (acc, str, i) =>
            acc + str + (values[i] != null ? String(values[i]) : ""),
          ""
        )
      );
  })();

// Canonical frame order + labels, mirroring helpers.py `_FRAME_LABELS`.
const FRAME_ORDER = ["today", "yesterday", "24h", "week", "last_week", "7d", "30d", "month", "last_month", "year", "365d"];
const FRAME_LABELS = {
  today: "Today",
  yesterday: "Yesterday",
  "24h": "Last 24 hours",
  week: "This week",
  last_week: "Last week",
  "7d": "Last 7 days",
  "30d": "Last 30 days",
  month: "This month",
  last_month: "Last month",
  year: "This year",
  "365d": "Last 365 days",
};

// Custom rolling frames (#61): "<N><unit>" keys (e.g. "12h", "3d") a user may
// add alongside the predefined frames. FRAME_ORDER is an ORDER HINT, not an
// allowlist — a discovered sensor carrying any frame attribute is kept; unknown
// (custom) frames sort AFTER the predefined ones, by their real duration. Mirror
// helpers.py parse_custom_frame / _custom_frame_label for the ENGLISH fallback
// label only; when a sensor carries the backend's localized frame_label
// attribute, frameLabelOf shows that instead.
const _FRAME_UNIT_SECONDS = { m: 60, h: 3600, d: 86400, w: 604800 };
const _FRAME_UNIT_WORD = { m: "minute", h: "hour", d: "day", w: "week" };
const _CUSTOM_FRAME_RE = /^([1-9]\d*)([mhdw])$/;
const _CUSTOM_FRAME_MIN_SECONDS = 60; // 1 minute (SCAN_INTERVAL)
const _CUSTOM_FRAME_MAX_SECONDS = 365 * 86400; // 365 days

// Exported for unit tests (harmless in-browser: an unused named export on a
// `type: module` script). Pure, deterministic, mirroring helpers.py —
// including the 1m floor / 365d ceiling, so an out-of-bounds hand-edited
// Lovelace key is rejected identically to the backend (and no absurd
// "Last 1e22 days" label can be synthesized from a garbage magnitude).
export function parseCustomFrame(key) {
  const m = _CUSTOM_FRAME_RE.exec(key);
  if (!m) return null;
  const secs = Number(m[1]) * _FRAME_UNIT_SECONDS[m[2]];
  if (secs < _CUSTOM_FRAME_MIN_SECONDS || secs > _CUSTOM_FRAME_MAX_SECONDS)
    return null;
  return secs;
}

export function customFrameLabel(key) {
  // "12h" -> "Last 12 hours"; null if not a valid custom key (caller falls back).
  const m = _CUSTOM_FRAME_RE.exec(key);
  if (!m || parseCustomFrame(key) === null) return null;
  const n = Number(m[1]);
  const word = _FRAME_UNIT_WORD[m[2]];
  return `Last ${n} ${word}${n === 1 ? "" : "s"}`;
}

export function frameOrderIndex(frame) {
  // Predefined frames keep their canonical position; custom frames sort after
  // all predefined (base offset) by duration, so ordering is stable.
  const i = FRAME_ORDER.indexOf(frame);
  if (i >= 0) return i;
  const secs = parseCustomFrame(frame);
  return secs === null ? Number.MAX_SAFE_INTEGER : FRAME_ORDER.length + secs;
}

export function frameLabelOf(frame, attrs) {
  // Prefer the backend-localized label (sensor `frame_label` attribute, HA
  // server language); fall back to the English predefined/custom label, then the
  // raw key. The fallback covers a cold start (no attrs yet) or an older backend
  // that doesn't expose frame_label.
  return (
    (attrs && attrs.frame_label) ||
    FRAME_LABELS[frame] ||
    customFrameLabel(frame) ||
    frame
  );
}

// Backend integration domain (device identifier + entity platform key). All of
// one tracker's entities live on a service device with identifier
// (DOMAIN, entry_id); the card discovers them by that device, never by parsing
// the entity_id string — so a user may rename any sensor's id freely.
const DOMAIN = "entity_state_tracker";

// translation_key values (backend TRANSLATION_KEY_*). The card charts the two
// per-frame metrics; the rest (percent/compliance/binary) aren't charted.
const TK_DURATION = "duration";
const TK_BREAKDOWN = "breakdown";
const TK_COMPLIANT = "compliant";
const CHART_METRICS = [TK_DURATION, TK_BREAKDOWN];

// Sort state names alphabetically, but keep the two "no reading" states
// (unavailable/unknown) at the end — they're noise, not a state you tracked on
// purpose. Mirrors the config-flow prefill sort so display and setup agree.
const _STATE_TAIL = { unavailable: 1, unknown: 1 };
function sortStates(states) {
  return [...states].sort((a, b) => {
    const ta = _STATE_TAIL[a] ? 1 : 0;
    const tb = _STATE_TAIL[b] ? 1 : 0;
    return ta - tb || String(a).localeCompare(String(b));
  });
}

// Effective frame selection for a card config: the `frames` array (a single
// `frames: today` string counts as one frame), or the legacy single `frame`
// string, ordered by frameOrderIndex. Empty = all frames. Shared by
// the card renderer and the editor so the two never drift. Exported for unit
// tests (harmless in-browser named export) — the "keep custom keys" behaviour
// has no other runnable guard.
export function selectedFrames(config) {
  const pick = config.frames ?? config.frame;
  const raw = Array.isArray(pick) ? pick : pick ? [pick] : [];
  // Keep every configured frame (predefined OR custom), ordered. Not an
  // allowlist — a custom key the user enabled must survive here.
  return [...raw].sort((a, b) => frameOrderIndex(a) - frameOrderIndex(b));
}

// Every frame a tracker actually publishes, in canonical order — the default
// selection for a fresh card so it opens with all real (enabled) frames checked.
function allFramesFor(hass, trackerId) {
  const set = new Set(
    trackerFrameSensors(hass, trackerId).map((s) => s.frame)
  );
  return [...set].sort((a, b) => frameOrderIndex(a) - frameOrderIndex(b));
}

// -----------------------------------------------------------------------------
// Deterministic per-state color.
//
// A state ALWAYS maps to the same color and a new slice never recolors existing
// ones. Common states get a SEMANTIC color (on=green, off=slate, home=green,
// away/off-ish=slate, unavailable/unknown=muted grey) so binary-sensor charts
// read intuitively; every other state hash-indexes into a fixed high-contrast
// categorical PALETTE (colorblind-friendly, no muddy red/blue pairs). Shared by
// pie, table and stacked bars, so all three agree.
// -----------------------------------------------------------------------------
const STATE_PALETTE = [
  "#4c8bf5", // blue
  "#f5a623", // amber
  "#7b61ff", // violet
  "#2ecc71", // green
  "#ff6b6b", // coral
  "#00b8a9", // teal
  "#e056fd", // magenta
  "#f9c80e", // yellow
  "#5f6caf", // indigo
  "#e17055", // burnt orange
];
const SEMANTIC_COLORS = {
  on: "#2ecc71",
  off: "#5c6b7a",
  home: "#2ecc71",
  away: "#5c6b7a",
  open: "#2ecc71",
  closed: "#5c6b7a",
  unavailable: "#9aa4ad",
  unknown: "#c2c8cf",
};

// Convert a stored state key ("train station", "not_home") to a
// human-readable label ("Train Station", "Not Home").
function toLabel(state) {
  return String(state)
    .replace(/_/g, " ")
    .replace(/(^|[\s])\S/g, (c) => c.toUpperCase());
}

// A person/device_tracker inside a zone reports that zone's friendly name as
// its state — but EST lowercases every state key for storage (engine.py), so
// "Zone One (Suffix)" becomes "zone one (suffix)". toLabel()
// only re-cases word-initial chars, so "(suffix)" can never recover its "S".
// Resolve the key back to the zone's LIVE friendly name from hass instead of
// reconstructing it. Returns null when no zone's friendly name matches.
//
// Gated to person/device_tracker by the CALLER: only those domains report a
// zone name as state, so a climate "away" or vacuum state that happens to
// match a zone's name must NOT be rewritten (mirrors config_flow's
// _ZONE_STATE_DOMAINS gate).
//
// Match key folds exactly like Python normalize_state (lowercase, `_`→space,
// collapse whitespace) so card and backend agree even if engine storage ever
// changes its separators. Ambiguous (two zones fold to one key) → null, never
// guess — same contract as helpers.zone_label_map.
function normalizeStateKey(s) {
  return String(s).trim().toLowerCase().replace(/_/g, " ").replace(/\s+/g, " ");
}
function zoneFriendlyName(hass, rawValue) {
  if (!hass || !hass.states || rawValue == null) return null;
  const key = normalizeStateKey(rawValue);
  let hit = null;
  for (const id in hass.states) {
    if (!id.startsWith("zone.")) continue;
    const friendly = hass.states[id].attributes?.friendly_name;
    if (friendly && normalizeStateKey(friendly) === key) {
      if (hit !== null && hit !== friendly) return null; // ambiguous → no guess
      hit = friendly;
    }
  }
  return hit;
}

function stateHashIndex(state, mod) {
  let h = 0x811c9dc5;
  const str = String(state);
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0) % mod;
}

function stateColor(state) {
  const key = String(state).toLowerCase();
  if (key in SEMANTIC_COLORS) return SEMANTIC_COLORS[key];
  return STATE_PALETTE[stateHashIndex(key, STATE_PALETTE.length)];
}

// -----------------------------------------------------------------------------
// Formatting helpers
// -----------------------------------------------------------------------------
// A number with ``digits`` decimals in the HA language ("1,5" in de); plain
// toFixed if Intl rejects the tag. Exported for unit tests.
export function fmtNum(value, digits, hass) {
  try {
    return new Intl.NumberFormat(haLanguage(hass), {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(value);
  } catch (e) {
    return Number(value).toFixed(digits);
  }
}

// The unit is picked from the ROUNDED value, so 3599 s reads "1.0 h", not
// "60 min", and 86399 s reads "1.0 d", not "24.0 h". Exported for unit tests.
export function fmtDuration(seconds, hass) {
  if (seconds == null || isNaN(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return t(hass, "duration_s", { n: fmtNum(s, 0, hass) });
  const m = s / 60;
  const mDigits = m < 10 ? 1 : 0;
  if (Number(m.toFixed(mDigits)) < 60)
    return t(hass, "duration_min", { n: fmtNum(m, mDigits, hass) });
  const h = m / 60;
  if (Number(h.toFixed(1)) < 24)
    return t(hass, "duration_h", { n: fmtNum(h, 1, hass) });
  return t(hass, "duration_d", { n: fmtNum(s / 86400, 1, hass) });
}

// Percent in the HA language's own style ("12.3%", "12,3 %"). Exported for tests.
export function fmtPct(pct, hass) {
  if (pct == null || isNaN(pct)) return "—";
  const n = Math.max(0, Math.min(100, Number(pct)));
  // A nonzero-but-tiny slice must not read "0.0%" (mirrors the backend sentinel);
  // display-only string, the numeric attribute stays numeric.
  const tiny = n > 0 && n < 0.1;
  let out;
  try {
    out = new Intl.NumberFormat(haLanguage(hass), {
      style: "percent",
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }).format((tiny ? 0.1 : n) / 100);
  } catch (e) {
    out = `${(tiny ? 0.1 : n).toFixed(1)}%`;
  }
  return tiny ? `<${out}` : out;
}

// "1 visit" / "N visits", in the locale's plural form.
function visitsText(hass, count) {
  return tn(hass, "visits", count, { count });
}

// The time zone dates are shown in, as HA's own frontend resolves it: the
// server's zone unless the user's profile picks "local" (the browser's zone).
// The backend's data_start is a SERVER-local midnight, so formatting it in the
// browser's zone could show the previous day.
function displayTimeZone(hass) {
  if (hass?.locale?.time_zone === "local") return undefined;
  return hass?.config?.time_zone || undefined;
}

// Exported for unit tests (harmless in-browser named export).
export function fmtDate(iso, timeZone, locale) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso);
  const opts = { year: "numeric", month: "short", day: "numeric" };
  try {
    return d.toLocaleDateString(locale, { ...opts, timeZone });
  } catch (e) {
    // Unknown zone or language tag (RangeError): fall back to the browser's.
    return d.toLocaleDateString(undefined, opts);
  }
}

// Compact "changed 2 h ago" / "since 14:32"-style suffix for the source
// entity's last_changed. Same-day → clock time ("since 14:32"); older → a
// coarse relative age ("changed 3 d ago"). Locale clock, no external deps.
function fmtClock(d, hass) {
  const opts = { hour: "2-digit", minute: "2-digit" };
  try {
    return d.toLocaleTimeString(haLanguage(hass), opts);
  } catch (e) {
    return d.toLocaleTimeString(undefined, opts); // invalid language tag
  }
}

function fmtLastChanged(iso, hass) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const now = Date.now();
  const diffMs = now - d.getTime();
  if (diffMs < 0) return "";
  const sameDay = new Date().toDateString() === d.toDateString();
  if (sameDay) {
    return t(hass, "since_time", {
      time: fmtClock(d, hass),
    });
  }
  const mins = Math.floor(diffMs / 60000);
  if (mins < 60) return tn(hass, "changed_min_ago", mins, { n: mins });
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return tn(hass, "changed_h_ago", hrs, { n: hrs });
  const days = Math.floor(hrs / 24);
  return tn(hass, "changed_d_ago", days, { n: days });
}

// Tooltip identity: one state appears in every frame row, so the label alone
// does not identify a segment; label + seconds + share does.
function tipKey(t) {
  return `${t.label}|${t.secs}|${t.pct}`;
}

// Tooltip position: anchor to the pointer and flip on both axes near the card
// edges so the tooltip is never clipped. Past the vertical midline it grows
// LEFT (translateX -100%), in the bottom band it grows UP (translateY -100%).
// CSS transforms do the sizing, so no width/height measurement is needed.
function tipStyle(t) {
  const w = t.w || 9999;
  const flipX = t.x > w / 2;
  const flipY = t.h != null && t.y + 96 > t.h;
  const left = flipX ? t.x - 12 : t.x + 12;
  const top = flipY ? t.y - 12 : t.y + 12;
  const tx = flipX ? "-100%" : "0";
  const ty = flipY ? "-100%" : "0";
  return `left:${left}px;top:${top}px;transform:translate(${tx}, ${ty});`;
}

// Registry-based discovery (mirrors the Entity Guard card). Every entity of one
// tracker lives on a service device with identifier (DOMAIN, entry_id); we key
// off that device_id and each entity's translation_key, NEVER the entity_id
// string — so a user may rename any sensor's id and the card still finds it.

// The device_id of the tracker whose config-entry id is `trackerId`, or "".
function deviceIdForTracker(hass, trackerId) {
  if (!hass || !trackerId) return "";
  const devices = hass.devices || {};
  for (const devId of Object.keys(devices)) {
    const ids = devices[devId]?.identifiers;
    if (!Array.isArray(ids)) continue;
    for (const pair of ids) {
      if (Array.isArray(pair) && pair[0] === DOMAIN && pair[1] === trackerId) {
        return devId;
      }
    }
  }
  return "";
}

// An entity's translation_key (registry entry, falling back to the live-state
// attribute HA copies onto states). This is the backend metric key
// (duration/breakdown/percent/…), stable across any entity_id rename.
function translationKeyOf(hass, id) {
  const entry = hass?.entities?.[id];
  const st = hass?.states?.[id];
  return entry?.translation_key || st?.attributes?.translation_key || null;
}

// The frame KEY a per-frame sensor reports, read straight off its `frame`
// attribute (backend emits the raw key: today/24h/7d/…). No id parsing.
function frameOf(hass, id) {
  return hass?.states?.[id]?.attributes?.frame ?? null;
}

// The chartable frame sensors of one tracker: sensor entities on the tracker's
// device whose translation_key is a chart metric (duration or breakdown) and
// which carry a frame. Returns [{entity_id, frame, translationKey}].
function trackerFrameSensors(hass, trackerId) {
  const devId = deviceIdForTracker(hass, trackerId);
  if (!devId) return [];
  const entities = hass.entities || {};
  const out = [];
  for (const id of Object.keys(entities)) {
    if (!id.startsWith("sensor.")) continue;
    if (entities[id]?.device_id !== devId) continue;
    const tk = translationKeyOf(hass, id);
    if (!CHART_METRICS.includes(tk)) continue;
    const frame = frameOf(hass, id);
    if (!frame) continue; // cold start before first coordinator refresh
    out.push({ entity_id: id, frame, translationKey: tk });
  }
  return out;
}

// True when the tracker's device has entities and every one of them is
// unavailable (or has no state at all) — e.g. the integration is unloaded.
function trackerUnavailable(hass, trackerId) {
  const devId = deviceIdForTracker(hass, trackerId);
  if (!devId) return false;
  const ids = Object.keys(hass.entities || {}).filter(
    (id) => hass.entities[id]?.device_id === devId
  );
  return (
    ids.length > 0 &&
    ids.every(
      (id) => (hass.states?.[id]?.state ?? "unavailable") === "unavailable"
    )
  );
}

// Discover every tracker present in `hass`, each as {trackerId, label} — the
// value the card's `tracker` config expects. Iterates the service devices this
// integration registers (identifier (DOMAIN, entry_id)); label = device name.
function trackerOptions(hass) {
  if (!hass) return [];
  const devices = hass.devices || {};
  const out = [];
  for (const devId of Object.keys(devices)) {
    const ids = devices[devId]?.identifiers;
    if (!Array.isArray(ids)) continue;
    for (const pair of ids) {
      if (Array.isArray(pair) && pair[0] === DOMAIN) {
        const dev = devices[devId];
        out.push({
          trackerId: pair[1],
          label: dev.name_by_user || dev.name || pair[1],
        });
        break;
      }
    }
  }
  return out.sort((a, b) => a.label.localeCompare(b.label));
}

// The tracker's device name, or "".
function deviceNameOf(hass, trackerId) {
  const devId = deviceIdForTracker(hass, trackerId);
  const dev = devId ? hass?.devices?.[devId] : null;
  return (dev && (dev.name_by_user || dev.name)) || "";
}

// -----------------------------------------------------------------------------
const cardStyles = css`
  :host {
    --est-text-primary: var(--primary-text-color, #212121);
    --est-text-secondary: var(--secondary-text-color, #727272);
    --est-divider: var(--divider-color, rgba(0, 0, 0, 0.12));
    --est-bar-bg: var(--disabled-color, #bdbdbd);
    /* Darker grey for the specific-mode pie's "other" (non-tracked time) slice,
       so it reads as distinct from the lighter --est-bar-bg "No data" slice. */
    --est-bar-bg-alt: var(--secondary-text-color, #727272);
    --est-accent: var(--primary-color, #7e57c2);
  }

  ha-card {
    overflow: hidden;
  }

  .card-header {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 16px 16px 8px;
  }

  .header-icon {
    --mdc-icon-size: 22px;
    color: var(--est-accent);
    flex-shrink: 0;
  }

  .title {
    font-size: 16px;
    font-weight: 500;
    color: var(--est-text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .header-text {
    min-width: 0;
    flex: 1;
  }

  .source-context {
    font-size: 12px;
    color: var(--est-text-secondary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    margin-top: 2px;
  }

  .source-context .current {
    color: var(--est-text-primary);
    font-weight: 500;
  }

  .source-context .source-link {
    color: var(--est-text-primary);
    font-weight: 500;
    cursor: pointer;
    border-radius: 3px;
  }

  .source-context .source-link:hover {
    color: var(--est-accent);
    text-decoration: underline;
  }

  .source-context .source-link:focus-visible {
    outline: 2px solid var(--est-accent);
    outline-offset: 1px;
  }

  .body {
    padding: 4px 16px 16px;
  }

  /* Group members (tier-1 live states) — a chart-agnostic block below .body */
  .group-members {
    padding: 0 16px 12px;
  }
  .group-members .gm-head {
    font-size: 12px;
    font-weight: 600;
    color: var(--est-text-secondary, var(--secondary-text-color));
    margin: 4px 0 6px;
  }
  .group-members .gm-list {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .group-members .gm-row {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 3px 0;
    font-size: 12px;
  }
  /* Neutral list bullet — a marker only, no per-member status meaning. */
  .group-members .gm-bullet {
    flex: 0 0 auto;
    color: var(--est-text-secondary, var(--secondary-text-color));
    opacity: 0.6;
  }
  .group-members .gm-name {
    flex: 1 1 auto;
    color: var(--est-text-primary, var(--primary-text-color));
    cursor: pointer;
    border-radius: 3px;
  }
  .group-members .gm-name:hover {
    color: var(--est-accent);
    text-decoration: underline;
  }
  .group-members .gm-name:focus-visible {
    outline: 2px solid var(--est-accent);
    outline-offset: 1px;
  }
  .group-members .gm-state {
    flex: 0 0 auto;
    color: var(--est-text-secondary, var(--secondary-text-color));
    cursor: pointer;
    border-radius: 3px;
  }
  .group-members .gm-state:hover {
    color: var(--est-accent);
    text-decoration: underline;
  }
  .group-members .gm-state:focus-visible {
    outline: 2px solid var(--est-accent);
    outline-offset: 1px;
  }

  .error-message {
    padding: 16px;
    color: var(--error-color, #f44336);
    font-size: 14px;
  }

  /* Bars */
  .bars-note {
    font-size: 13px;
    font-weight: 500;
    color: var(--est-text-primary);
    margin-bottom: 8px;
  }

  .bar-row {
    margin: 12px 0;
  }

  .clickable {
    cursor: pointer;
    border-radius: 6px;
  }

  .clickable:focus-visible {
    outline: 2px solid var(--est-accent);
    outline-offset: 2px;
  }

  .bar-label {
    display: flex;
    justify-content: space-between;
    font-size: 13px;
    margin-bottom: 4px;
    color: var(--est-text-primary);
  }

  .bar-label .frame {
    font-weight: 500;
  }

  .bar-label .value {
    color: var(--est-text-secondary);
  }

  .bar-track {
    position: relative;
    height: 10px;
    border-radius: 5px;
    background: var(--est-bar-bg);
    overflow: hidden;
  }

  /* Stacked track: segments laid side by side — one per state (+ other/no-data),
     for both all-states and specific mode, instead of one absolute fill. */
  .bar-track-stacked {
    display: flex;
  }

  .bar-seg {
    height: 100%;
  }

  /* Positioning context for the hover/tap tooltip (absolute within the card). */
  .card-body-wrap {
    position: relative;
  }

  /* Styled hover/tap tooltip for pie slices + bar segments — themed, instant,
     touch-friendly (matches the HA / apexcharts-card norm, unlike OS title). */
  .est-tooltip {
    position: absolute;
    z-index: 5;
    pointer-events: none;
    min-width: 96px;
    max-width: 220px;
    padding: 6px 9px;
    border-radius: 6px;
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.28);
    border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.12));
    font-size: 12px;
    line-height: 1.35;
  }

  .est-tooltip-head {
    display: flex;
    align-items: center;
    gap: 6px;
    font-weight: 600;
  }

  .est-tooltip-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    flex: 0 0 auto;
  }

  .est-tooltip-label {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .est-tooltip-metric {
    margin-top: 2px;
  }

  .est-tooltip-sub {
    margin-top: 1px;
    color: var(--secondary-text-color);
    font-size: 11px;
  }

  /* Compliance status chip: met vs not-met symbol + score/target text, in place
     of the old second bar (a single pass/fail flag reads clearer than a bar). */
  .bar-compliance-status {
    display: flex;
    align-items: baseline;
    gap: 6px;
    font-size: 12px;
    margin-top: 4px;
  }

  .bar-compliance-status .mark {
    font-weight: 700;
    line-height: 1;
  }

  .bar-compliance-status.met .mark {
    color: var(--success-color, #4caf50);
  }

  .bar-compliance-status.unmet .mark {
    color: var(--error-color, #f44336);
  }

  .bar-compliance-status .text {
    color: var(--est-text-secondary);
  }

  .transitions {
    font-size: 12px;
    color: var(--est-text-secondary);
    margin-top: 3px;
  }

  .incomplete {
    background-image: repeating-linear-gradient(
      45deg,
      transparent,
      transparent 4px,
      rgba(255, 255, 255, 0.25) 4px,
      rgba(255, 255, 255, 0.25) 8px
    );
  }

  .since {
    font-size: 11px;
    font-style: italic;
    color: var(--est-text-secondary);
    margin-left: 6px;
  }

  /* Pie / donut */
  .pie-charts {
    display: flex;
    align-items: flex-start;
    justify-content: center;
    gap: 24px;
    flex-wrap: wrap;
    padding-top: 8px;
  }

  /* Multi-frame: frames stack vertically (one pie below the next). Each frame is
     a .pie-frame row holding its donut + optional gauge side by side. */
  .pie-charts:has(.pie-frame) {
    flex-direction: column;
    flex-wrap: nowrap;
    align-items: center;
  }
  .pie-frame {
    display: flex;
    align-items: flex-start;
    gap: 24px;
    flex-wrap: wrap;
  }
  .pie-frame + .pie-frame {
    border-top: 1px solid var(--divider-color, #e0e0e0);
    padding-top: 16px;
  }

  /* One chart column: caption, then the donut+legend group. flex:0 1 auto +
     max-width:100% so it never grows past the card (no white gap on a wide
     card — the old 0 0 auto intent) but DOES shrink to the card's inner width
     on a narrow 4-across card. Without the shrink + ceiling the column sized to
     its content (donut ~130px + legend up to 260px ≈ 390px) and overflowed the
     ha-card{overflow:hidden} box, clipping the pinned legend value ("· 100.0%").
     min-width:0 lets it shrink past its content min; the legend then shrinks in
     place beside the donut (see .pie-body.beside / .legend below). */
  .pie-chart {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    flex: 0 1 auto;
    min-width: 0;
    max-width: 100%;
  }

  /* A solo (beside) chart left-aligns its column so the donut+legend row hugs
     the left edge instead of centering awkwardly. Stacked (two-chart) columns
     stay centered. */
  .pie-chart:has(.pie-body.beside) {
    align-items: flex-start;
  }

  /* Donut + legend. Default stacks (legend below); .beside is a solo chart
     with the legend to the right of the donut. */
  .pie-body {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
  }

  .pie-body.beside {
    flex-direction: row;
    align-items: center;
    gap: 16px;
    /* nowrap: the legend stays BESIDE the donut and SHRINKS in place (label
       ellipsizes, value stays) instead of wrapping under it on a narrow card.
       Pairs with .legend flex:1 1 0 below — the legend sizes from the row's
       leftover width after the fixed donut, not from its own content, so it
       fits beside at any card width. (Earlier flex-wrap:wrap moved the legend
       under the donut once .pie-chart became shrinkable — a behaviour change;
       keep it beside.) */
    flex-wrap: nowrap;
    justify-content: flex-start;
  }

  .pie-svg {
    flex-shrink: 0;
  }

  .legend {
    /* basis 0: take the row's leftover width (after the fixed donut) rather
       than sizing to content, so the legend shrinks to fit beside the donut and
       the label ellipsis engages instead of the value clipping or wrapping. */
    flex: 1 1 0;
    min-width: 0;
    max-width: 260px;
  }

  /* Each legend row: swatch in a left column, then the text stacked in two
     lines (name on top, value below). Stacking the value under the name means
     the two never compete for horizontal width, so a long name can never shove
     the value off the card — the clip class of bug is gone by construction, not
     by shrink/ellipsis tuning. */
  .legend-item {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    font-size: 13px;
    margin: 6px 0;
    color: var(--est-text-primary);
    min-width: 0;
  }

  .legend-text {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  /* The state name on its own line; still ellipsizes if absurdly long so the
     row never forces the column wider than the card. */
  .legend-label {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .legend-swatch {
    width: 12px;
    height: 12px;
    border-radius: 3px;
    flex-shrink: 0;
  }

  /* In the stacked pie legend only, nudge the swatch down to sit centered on
     the first (name) text line. Scoped to .legend-item so the table/bars view
     that also uses .legend-swatch inline is unaffected. */
  .legend-item .legend-swatch {
    margin-top: 3px;
  }

  /* The duration·% on its own line under the name — always fully visible. */
  .legend-value {
    color: var(--est-text-secondary);
    white-space: nowrap;
  }

  .frame-picker {
    font-size: 12px;
    color: var(--est-text-secondary);
    padding-bottom: 4px;
  }

  /* Table */
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }

  th,
  td {
    text-align: right;
    padding: 7px 10px;
    /* tabular-nums keeps digits the same width so columns line up. */
    font-variant-numeric: tabular-nums;
  }

  th:first-child,
  td:first-child {
    text-align: left;
  }

  /* State column takes the slack; duration/% stay tight and right-aligned. */
  .state-col {
    width: 100%;
    text-align: left;
  }

  thead th {
    color: var(--est-text-primary);
    font-weight: 600;
    border-bottom: 2px solid var(--est-divider);
    white-space: nowrap;
  }

  tbody td {
    border-bottom: 1px solid var(--est-divider);
  }

  /* Zebra + hover so the rows stay scannable. */
  tbody tr:nth-child(even) {
    background: color-mix(in srgb, var(--est-text-primary) 4%, transparent);
  }

  tbody tr:hover {
    background: color-mix(in srgb, var(--est-accent) 10%, transparent);
  }

  /* Class was on the span, not the td — the old td.state-cell selector never
     matched. Now it styles the swatch+label group directly. */
  .state-cell {
    display: flex;
    align-items: center;
    gap: 8px;
    font-weight: 500;
  }

  /* Value cell: a per-cell mini-bar (state color, width = share of frame) sits
     behind the number as a low-alpha background, giving the grid a scan anchor
     without a separate column. Theme-safe via color-mix on the state color. */
  td.value-cell {
    background-image: var(--cell-bar, none);
    background-repeat: no-repeat;
    background-position: right center;
  }

  .cell-primary {
    color: var(--est-text-primary);
  }

  .cell-secondary {
    color: var(--est-text-secondary);
    font-size: 11px;
  }

  .compliance-mark {
    font-weight: 700;
    margin-right: 3px;
  }

  /* Frame rows carry the window totals; their state sub-rows sit beneath as a
     drill-down. Weight the frame label and indent + lighten the sub-rows so the
     nesting reads without a separate table. */
  .frame-row td {
    font-weight: 600;
  }

  .state-indent {
    padding-left: 18px;
    font-weight: 400;
  }
`;

class EntityStateTrackerCard extends LitElement {
  static get properties() {
    return {
      hass: { attribute: false },
      _config: { state: true },
      _tip: { state: true },
    };
  }

  static get styles() {
    return cardStyles;
  }

  static getConfigElement() {
    return document.createElement("entity-state-tracker-card-editor");
  }

  static getStubConfig(hass) {
    // Preview: offer the first discovered tracker (by its config-entry id).
    // Harmless literal fallback if none is present.
    const [first] = trackerOptions(hass);
    const tracker_id = first ? first.trackerId : "";
    // Fresh card opens with every real (enabled) frame checked. Empty stays "all"
    // at render, but pre-checking makes the default explicit and editable.
    const frames = allFramesFor(hass, tracker_id);
    return {
      tracker_id,
      chart: "bars",
      ...(frames.length ? { frames } : {}),
    };
  }

  // Slices visible in the legend / donut / bar / table: drop anything under a
  // second. That covers both DERIVED filler (other / No-data float residue) and
  // REAL tracked states that recorded no time in the window — both render as
  // "0 s · 0.0%" clutter with nothing to see. The slice builders emit the full
  // set (they don't dust-filter); every render path routes through here so the
  // threshold lives in one place. Exposed as a static so it is unit-testable
  // without a DOM (the render methods that call it are not).
  static _visibleSlices(slices) {
    return slices.filter((s) => s.secs >= 1);
  }

  constructor() {
    super();
    this._config = {};
    // Dismiss a pinned (tapped) tooltip when the user taps anywhere else,
    // inside the card or out. A tap on a segment never gets here: _tapTip
    // stops its propagation. Bound once so add/removeEventListener pair up.
    this._onDocPointer = () => {
      if (this._tip && this._tip.pinned) this._hideTip();
    };
  }

  connectedCallback() {
    super.connectedCallback();
    document.addEventListener("click", this._onDocPointer);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    document.removeEventListener("click", this._onDocPointer);
  }

  setConfig(config) {
    // The first setConfig runs before hass is set; read the language off HA's root.
    const hass = this.hass ?? rootHass();
    if (!config || !config.tracker_id) {
      throw new Error(t(hass, "error_no_tracker_id"));
    }
    const chart = config.chart || "bars";
    if (!["bars", "pie", "table"].includes(chart)) {
      throw new Error(t(hass, "error_unknown_chart", { chart }));
    }
    this._config = { chart, ...config };
  }

  getCardSize() {
    return this._config.chart === "table" ? 4 : 3;
  }

  shouldUpdate(changedProps) {
    if (changedProps.has("_config") || changedProps.has("_tip")) return true;
    if (!this.hass) return false;
    const oldHass = changedProps.get("hass");
    if (!oldHass) return true;
    if (haLanguage(oldHass) !== haLanguage(this.hass)) return true;
    // A registry change (entity/device added, removed or renamed) can change
    // discovery and labels; HA only replaces these objects when they change.
    if (
      oldHass.entities !== this.hass.entities ||
      oldHass.devices !== this.hass.devices
    ) {
      return true;
    }
    for (const id of this._watchedIds()) {
      if (oldHass.states[id] !== this.hass.states[id]) return true;
    }
    return false;
  }

  // Every entity whose state can change what the card shows: ALL of the
  // tracker's device entities (not just the chartable frame sensors — an
  // unavailable sensor carries no `frame` attribute, so frame-based discovery
  // would miss the very change that should re-render), the tracked source
  // entity, its group members, and the zones when the source reports zone
  // names (person/device_tracker).
  _watchedIds() {
    const hass = this.hass;
    const ids = new Set();
    const devId = deviceIdForTracker(hass, this._config.tracker_id);
    if (!devId) return ids;
    let sourceId = null;
    for (const [id, entry] of Object.entries(hass.entities || {})) {
      if (entry?.device_id !== devId) continue;
      ids.add(id);
      sourceId ??= hass.states[id]?.attributes?.source_entity ?? null;
    }
    if (!sourceId) return ids;
    ids.add(sourceId);
    const members = hass.states[sourceId]?.attributes?.entity_id;
    if (Array.isArray(members)) members.forEach((m) => ids.add(m));
    const domain = sourceId.split(".", 1)[0];
    if (domain === "person" || domain === "device_tracker") {
      for (const id of Object.keys(hass.states)) {
        if (id.startsWith("zone.")) ids.add(id);
      }
    }
    return ids;
  }

  // The tracker's chartable frame sensors, discovered by device_id +
  // translation_key (never by parsing the entity_id — ids are user-renameable).
  // Reads each sensor's frame from its `frame` attribute. Returns the render
  // shape {entity_id, frame, state, attrs} in canonical frame order.
  _trackerSensors() {
    const found = trackerFrameSensors(this.hass, this._config.tracker_id);
    const out = found.map(({ entity_id, frame }) => {
      const st = this.hass.states[entity_id];
      return { entity_id, frame, state: st.state, attrs: st.attributes };
    });
    out.sort((a, b) => frameOrderIndex(a.frame) - frameOrderIndex(b.frame));
    return out;
  }

  // Frames the card is configured to show (see module-level selectedFrames).
  _selectedFrames() {
    return selectedFrames(this._config);
  }

  _framesToShow(sensors) {
    const filter = this._selectedFrames();
    if (filter.length === 0) return sensors;
    return sensors.filter((s) => filter.includes(s.frame));
  }

  render() {
    if (!this._config || !this.hass) {
      return html`<ha-card
        ><div class="error-message">${t(this.hass, "not_configured")}</div></ha-card
      >`;
    }
    const all = this._trackerSensors();
    if (all.length === 0) {
      // An unavailable sensor carries no `frame` attribute, so discovery finds
      // nothing — tell that apart from a tracker that truly has no sensors.
      const down = trackerUnavailable(this.hass, this._config.tracker_id);
      return html`<ha-card>
        <div class="error-message">
          ${t(this.hass, down ? "sensors_unavailable" : "no_sensors")}
        </div>
      </ha-card>`;
    }
    const sensors = this._framesToShow(all);
    if (sensors.length === 0) {
      return html`<ha-card>
        <div class="error-message">${t(this.hass, "no_frames_match")}</div>
      </ha-card>`;
    }

    const title = this._config.title ?? this._deriveTitle(sensors);
    let body;
    if (this._config.chart === "pie") body = this._renderPie(sensors);
    else if (this._config.chart === "table") body = this._renderTable(sensors);
    else body = this._renderBars(sensors);

    return html`<ha-card>
      <div class="card-header">
        <ha-icon class="header-icon" icon="mdi:chart-timeline-variant"></ha-icon>
        <div class="header-text">
          <div class="title" title="${title}">${title}</div>
          ${this._renderSourceContext(sensors)}
        </div>
      </div>
      <div class="card-body-wrap">
        <div class="body">${body}</div>
        ${this._renderGroupMembers(sensors)}
        ${this._renderTip()}
      </div>
    </ha-card>`;
  }

  // Live member states for a GROUP tracked entity (tier-1 group expand). When the
  // tracked source entity is a domain-group helper (it carries an `entity_id`
  // attribute listing its members) AND the card's `show_group_members` option is
  // on, render a flat list of each member with its CURRENT state. This is a
  // chart-agnostic sibling of `.body` (renders identically under bars/pie/table),
  // mirroring `_renderTip`.
  //
  // IMPORTANT: re-validates group-ness here independent of the config flag — a
  // stale `show_group_members: true` can persist in a saved config after the
  // tracked entity stopped being a group (same stale-key class as the gauge
  // option), so the flag means "user asked", not "safe to render". Degrades to
  // `nothing` (like `_renderSourceContext`) when the option is off, the source
  // isn't a group, or it's unavailable — never a crash or an empty box.
  _renderGroupMembers(sensors) {
    if (!this._config.show_group_members) return nothing;
    const sourceId = (sensors[0]?.attrs || {}).source_entity;
    if (!sourceId) return nothing;
    const src = this.hass.states[sourceId];
    const members = src?.attributes?.entity_id;
    // Re-validate: a real domain group exposes entity_id as a non-empty array.
    if (!Array.isArray(members) || members.length === 0) return nothing;

    const rows = members.map((mid) => {
      const st = this.hass.states[mid];
      const friendly =
        (st && st.attributes && st.attributes.friendly_name) || mid;
      // Show the member's state the SAME way HA does (device-class label +
      // locale) with the raw state in parens — e.g. "Clear (off)" — via the
      // shared Entity-Guard-style formatter, consistent with the top row and the
      // breakdown rows. "unavailable" when the member isn't in hass.
      const state = st
        ? this._formatStateDisplay(st, st.state)
        : t(this.hass, "entity_unavailable");
      return html`<li class="gm-row">
        <span class="gm-bullet">•</span>
        <span
          class="gm-name"
          role="button"
          tabindex="0"
          @click=${(e) => this._handleEntityClick(e, mid)}
          @keydown=${(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              this._handleEntityClick(e, mid);
            }
          }}
          >${friendly}</span
        >
        <span
          class="gm-state"
          role="button"
          tabindex="0"
          @click=${(e) => this._handleEntityClick(e, mid)}
          @keydown=${(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              this._handleEntityClick(e, mid);
            }
          }}
          >${state}</span
        >
      </li>`;
    });

    return html`<div class="group-members">
      <div class="gm-head">${t(this.hass, "members_heading")}</div>
      <ul class="gm-list">
        ${rows}
      </ul>
    </div>`;
  }

  // Per-card context for the tracked SOURCE entity (all frames share one
  // source). Reads the `source_entity` attribute the backend exposes on every
  // frame sensor; resolves its friendly name + live state + last_changed from
  // hass.states. Degrades to nothing when the attribute is absent (older
  // sensor) or the source entity isn't in hass (unloaded/unknown).
  _renderSourceContext(sensors) {
    const sourceId = (sensors[0]?.attrs || {}).source_entity;
    if (!sourceId) return nothing;
    const st = this.hass.states[sourceId];
    const friendly = (st && st.attributes && st.attributes.friendly_name) || sourceId;
    // The source name opens the tracked entity's more-info dialog (EA parity).
    // role/tabindex + Enter/Space keep it keyboard-accessible; the click fires
    // hass-more-info for the SOURCE entity (not the tracker sensor).
    const name = html`<span
      class="source-link"
      role="button"
      tabindex="0"
      @click=${(e) => this._handleEntityClick(e, sourceId)}
      @keydown=${(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          this._handleEntityClick(e, sourceId);
        }
      }}
      >${friendly}</span
    >`;
    if (!st) {
      return html`<div
        class="source-context"
        title="${t(this.hass, "tracking_unavailable", { name: friendly })}"
      >
        ${t(this.hass, "tracking_unavailable", { name })}
      </div>`;
    }
    const changed = fmtLastChanged(st.last_changed, this.hass);
    // "Clear (off)" style via the shared formatter — consistent with the member
    // list and the breakdown rows.
    const stateLabel = this._formatStateDisplay(st, st.state);
    // The context line is one nowrap line that ellipsizes when long — the
    // "since …" tail is the first thing clipped on a narrow card. A native
    // title gives the full text on hover/long-press without a custom tooltip.
    const fullContext =
      t(this.hass, "tracking_now", { name: friendly, state: stateLabel }) +
      (changed ? ` · ${changed}` : "");
    const stateLink = html`<span
        class="current source-link"
        role="button"
        tabindex="0"
        @click=${(e) => this._handleEntityClick(e, sourceId)}
        @keydown=${(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            this._handleEntityClick(e, sourceId);
          }
        }}
        >${stateLabel}</span
      >`;
    return html`<div class="source-context" title="${fullContext}">
      ${t(this.hass, "tracking_now", { name, state: stateLink })}${changed
        ? html` · ${changed}`
        : nothing}
    </div>`;
  }

  // Open the more-info dialog for an entity (EA parity). Stops propagation so a
  // click on the source name doesn't also trigger any card-level handler; fires
  // the standard `hass-more-info` event HA's dialog manager listens for. Guards
  // a missing/non-string id (never dispatches an empty more-info).
  _handleEntityClick(e, entityId) {
    e.stopPropagation();
    if (typeof entityId !== "string" || !entityId) return;
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        detail: { entityId },
        bubbles: true,
        composed: true,
      })
    );
  }

  // --- State display formatting (ported from the Entity Guard card, which
  // handles the cases: numeric passthrough, device-class translation, and the
  // "label == raw" dedup so we don't print redundant "Off (off)"). Produces
  // "Clear (off)" — the device-class/localized label plus the raw state EST
  // actually tracks — used uniformly in the top row, the member list, AND the
  // breakdown/table rows so the whole card speaks one language. ---
  _applyStateFormat(stateObj, rawValue) {
    // A numeric state (a value sensor) has no device-class label — show as-is.
    if (!isNaN(parseFloat(rawValue))) return rawValue;
    let label = rawValue;
    if (this.hass.formatEntityState) {
      try {
        label = this.hass.formatEntityState(stateObj) ?? rawValue;
      } catch (e) {}
    }
    // No translation happened (label is just the raw state) → don't duplicate.
    if (label.toLowerCase() === rawValue.toLowerCase()) return label;
    return `${label} (${rawValue})`;
  }

  // Display string for a LIVE entity state (top row, group members).
  _formatStateDisplay(stateObj, rawValue) {
    if (!stateObj || rawValue == null)
      return rawValue ?? t(this.hass, "state_unknown");
    return this._applyStateFormat(stateObj, rawValue);
  }

  // Display string for a RAW state VALUE that has no live state object of its
  // own — the breakdown/table rows, keyed by raw tracked states like "off".
  // Fabricate a stateObj from the source entity's attributes so
  // formatEntityState can resolve its device_class (mirrors Entity Guard's
  // _formatHypotheticalState). Falls back to toLabel() (title-cased raw) when
  // there's no live source or formatter — preserving the pre-existing label
  // style for plain states that have no device-class translation.
  _formatTrackedState(sourceId, rawValue) {
    if (rawValue == null) return t(this.hass, "state_unknown");
    // Ground truth for a zone state: the zone's LIVE friendly name in hass,
    // not the lowercased key re-cased by toLabel (which mangles "(Suffix)").
    // ONLY for person/device_tracker — the domains whose state IS a zone name;
    // any other domain's state that collides with a zone name is NOT a zone.
    const domain = typeof sourceId === "string" ? sourceId.split(".", 1)[0] : "";
    if (domain === "person" || domain === "device_tracker") {
      const zone = zoneFriendlyName(this.hass, rawValue);
      if (zone) return zone;
    }
    const existing = sourceId ? this.hass.states[sourceId] : null;
    if (!existing || !this.hass.formatEntityState) return toLabel(rawValue);
    const fakeState = {
      ...existing,
      state: rawValue,
      attributes: { ...existing.attributes },
    };
    const out = this._applyStateFormat(fakeState, rawValue);
    // _applyStateFormat returns the raw value unchanged when no device-class
    // translation applies; title-case it (toLabel) for display consistency.
    return out === rawValue ? toLabel(rawValue) : out;
  }

  // ---------------------------------------------------------------------------
  // Shared hover/tap tooltip for pie slices + bar segments (matches the HA /
  // apexcharts-card norm — a styled, instant, themed tooltip, not the OS `title`
  // box which never appears on touch). One reactive `_tip` slot; the tooltip div
  // is rendered once at the card root and positioned to the pointer.
  //
  // Mobile: pointer events fire for mouse AND pen; touch has no hover, so a
  // segment TAP pins the tooltip and stops the row's more-info click from also
  // firing. Any other click or tap, inside the card or out, dismisses it.
  // Desktop hover just tracks the pointer and clears on leave.
  // ---------------------------------------------------------------------------
  _showTip(e, info) {
    // Position relative to the card so the tooltip stays put on scroll and is
    // clamped inside the card box (no viewport spill on a narrow phone).
    const card = this.renderRoot?.querySelector(".card-body-wrap");
    const rect = card
      ? card.getBoundingClientRect()
      : { left: 0, top: 0, width: 9999, height: 9999 };
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    // Same segment already shown (a pointermove): move the rendered tooltip in
    // place. Mutating _tip without reassigning it skips Lit's re-render, so
    // hovering costs one style write per move instead of a full card render.
    const el = this.renderRoot?.querySelector(".est-tooltip");
    const t = this._tip;
    if (el && t && !t.pinned && tipKey(t) === tipKey(info)) {
      Object.assign(t, { x, y, w: rect.width, h: rect.height });
      el.setAttribute("style", tipStyle(t));
      return;
    }
    this._tip = { ...info, x, y, w: rect.width, h: rect.height };
  }

  _hideTip() {
    if (this._tip) this._tip = null;
  }

  // Hover handlers. Touch has no hover: a tap fires pointerenter → pointerleave
  // → click, and letting enter/leave touch the tip would reset the pin before
  // the click could toggle it. So touch is handled by _tapTip alone, and a
  // pinned tip ignores hover until it is dismissed.
  _hoverTip(e, info) {
    if (e.pointerType === "touch" || this._tip?.pinned) return;
    this._showTip(e, info);
  }

  _leaveTip(e) {
    if (e.pointerType === "touch" || this._tip?.pinned) return;
    this._hideTip();
  }

  // Tap/click pins: show + swallow the click so the row more-info doesn't also
  // open. A second tap on the SAME segment toggles it off. Segments are told
  // apart by tipKey, since one state appears in every frame row.
  _tapTip(e, info) {
    e.stopPropagation();
    if (this._tip?.pinned && tipKey(this._tip) === tipKey(info)) {
      this._hideTip();
      return;
    }
    this._showTip(e, info);
    this._tip = { ...this._tip, pinned: true };
  }

  _renderTip() {
    const tip = this._tip;
    if (!tip) return nothing;
    const hass = this.hass;
    return html`<div
      class="est-tooltip"
      style="${tipStyle(tip)}"
      role="tooltip"
    >
      <div class="est-tooltip-head">
        <span class="est-tooltip-dot" style="background:${tip.color}"></span>
        <span class="est-tooltip-label">${tip.label}</span>
      </div>
      <div class="est-tooltip-metric">
        ${fmtDuration(tip.secs, hass)} · ${fmtPct(tip.pct, hass)}
      </div>
      ${tip.count != null
        ? html`<div class="est-tooltip-sub">
            ${visitsText(hass, tip.count)}${tip.avg != null
              ? html` · ${t(hass, "tooltip_avg", {
                  duration: fmtDuration(tip.avg, hass),
                })}`
              : nothing}
          </div>`
        : nothing}
    </div>`;
  }
  // "compliant", matching frame), or null. Keyed off the bar sensor's OWN
  // device_id so it works no matter how the tracker was configured, and never
  // parses an entity_id string (rename-safe).
  _frameCompliantId(s) {
    const devId = this.hass?.entities?.[s.entity_id]?.device_id;
    if (!devId) return null;
    const entities = this.hass.entities || {};
    // ponytail: O(rows×entities) scan per render. A render runs when one of the
    // card's watched entities changes (shouldUpdate) or a tooltip opens, moves
    // to another segment or closes; pointermove over one segment does not
    // render. Index entities by device_id if this shows up on huge installs.
    for (const id of Object.keys(entities)) {
      if (!id.startsWith("binary_sensor.")) continue;
      if (entities[id].device_id !== devId) continue;
      if (translationKeyOf(this.hass, id) !== TK_COMPLIANT) continue;
      if (frameOf(this.hass, id) === s.frame) return id;
    }
    return null;
  }

  _deriveTitle(sensors) {
    // The device carries the human name the user configured ("Entity State
    // Tracker — Global, Any Light"); read it from the registry by tracker_id.
    // Fall back to the source entity's friendly name only when the device
    // registry isn't reachable (e.g. card preview without a full hass).
    return (
      deviceNameOf(this.hass, this._config.tracker_id) ||
      (sensors[0]?.attrs || {}).source_entity ||
      "Entity State Tracker"
    );
  }

  // A sensor is a breakdown (all-states) sensor when it has NO tracked_states
  // set. Specific-mode duration sensors ALWAYS carry tracked_states (and now a
  // tracked-only breakdown_seconds too), so we cannot key off breakdown_seconds
  // presence — that would misroute specific sensors into the all-states branch.
  _isBreakdown(s) {
    return s.attrs && s.attrs.tracked_states == null;
  }

  // "since <date>" tag on a frame whose recorded data starts inside the window.
  _dataSince(a) {
    const date = fmtDate(
      a.data_start,
      displayTimeZone(this.hass),
      haLanguage(this.hass)
    );
    return html`<span class="since">${t(this.hass, "data_since", { date })}</span>`;
  }

  _incomplete(attrs) {
    return (attrs.window_coverage != null && attrs.window_coverage < 1) ||
      attrs.has_gap === true;
  }

  // ---------------------------------------------------------------------------
  // Bars: one row per frame. % fill + "6.2 h · 26%"; compliance pass/fail chip
  // (✓/✗ + score) when a target is set; transition line from counts/avg_duration_seconds.
  // ---------------------------------------------------------------------------
  _renderBars(sensors) {
    // Header rows above the bars: the tracked state(s) and the compliance target
    // (stated once, instead of repeating "(target ≥ N%)" on every row's chip).
    const header = this._metaHeader(sensors[0]?.attrs || {});
    const rows = sensors.map((s) => {
      const a = s.attrs || {};
      let pct;
      let durSecs;
      if (this._isBreakdown(s)) {
        // Dominant state's slice for the bar; state name is s.state.
        durSecs = (a.breakdown_seconds || {})[s.state];
        pct = (a.breakdown_pct || {})[s.state];
      } else {
        // Prefer the raw seconds attr (HA serves s.state already unit-converted
        // to hours, so Number(s.state) here is unit-ambiguous). Fall back only
        // for older backends without duration_seconds.
        durSecs =
          a.duration_seconds != null ? Number(a.duration_seconds) : Number(s.state);
        pct = a.percent;
      }
      const incomplete = this._incomplete(a);
      const label = this._isBreakdown(s)
        ? this._formatTrackedState(a.source_entity, s.state)
        : "";
      const compliantId = this._frameCompliantId(s);
      // Row opens its own duration/breakdown sensor; the compliance chip opens
      // that frame's Compliant binary sensor instead (its click stops bubbling).
      return html`<div
        class="bar-row clickable"
        role="button"
        tabindex="0"
        @click=${(e) => this._handleEntityClick(e, s.entity_id)}
        @keydown=${(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            this._handleEntityClick(e, s.entity_id);
          }
        }}
      >
        <div class="bar-label">
          <span class="frame"
            >${frameLabelOf(s.frame, s.attrs)}${label
              ? html` <span class="cell-secondary">· ${label}</span>`
              : nothing}</span
          >
          <span class="value"
            >${fmtDuration(durSecs, this.hass)} · ${fmtPct(pct, this.hass)}${incomplete &&
            a.data_start
              ? this._dataSince(a)
              : nothing}</span
          >
        </div>
        <div class="bar-track bar-track-stacked">
          ${EntityStateTrackerCard._visibleSlices(
              this._isBreakdown(s) ? this._breakdownSlices(a) : this._specificSlices(a, s)
            )
            .map((seg) => {
              // Stacked segment per state (+ other / no-data), width = its share
              // of the window, same colors as pie/table. Real states carry
              // count/avg; derived fillers don't.
              const w =
                seg.pct == null ? 0 : Math.max(0, Math.min(100, Number(seg.pct)));
              const info = {
                label: seg.derived
                  ? seg.state
                  : this._formatTrackedState(a.source_entity, seg.state),
                secs: seg.secs,
                pct: seg.pct,
                color: seg.color,
                count: seg.count != null ? seg.count : null,
                avg: seg.avg != null ? seg.avg : null,
              };
              return html`<div
                class="bar-seg ${incomplete && !seg.derived ? "incomplete" : ""}"
                style="width:${w}%;background:${seg.color};"
                @pointerenter=${(e) => this._hoverTip(e, info)}
                @pointermove=${(e) => this._hoverTip(e, info)}
                @pointerleave=${(e) => this._leaveTip(e)}
                @click=${(e) => this._tapTip(e, info)}
              ></div>`;
            })}
        </div>
        ${a.compliance_percent != null
          ? this._complianceStatus(a, compliantId)
          : nothing}
        ${this._transitionLine(a, this._isBreakdown(s) ? s.state : null)}
      </div>`;
    });
    return html`${header}${rows}`;
  }

  // Compliance status chip: pass/fail mark + score, replacing the old second
  // bar. Met = score ≥ threshold (or no threshold → always met, just informational).
  // ✓ green when met, ✗ red when a threshold exists and is missed. Plain unicode
  // marks (no icon dep). The target itself is stated once in the bars header, not
  // repeated per row. Caller gated on compliance_percent. When compliantId is set
  // the chip opens that frame's Compliant binary sensor (click stops bubbling so
  // it doesn't also trigger the row's duration more-info).
  _complianceStatus(a, compliantId) {
    const pct = Number(a.compliance_percent);
    const hasTarget = a.target_threshold != null;
    const met = !hasTarget || pct >= Number(a.target_threshold);
    const text = t(
      this.hass,
      hasTarget ? (met ? "compliance_met" : "compliance_unmet") : "compliance_score",
      { pct: fmtPct(a.compliance_percent, this.hass) }
    );
    const clickable = compliantId
      ? {
          class: `bar-compliance-status clickable ${met ? "met" : "unmet"}`,
          role: "button",
          tabindex: "0",
          click: (e) => this._handleEntityClick(e, compliantId),
          keydown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              this._handleEntityClick(e, compliantId);
            }
          },
        }
      : null;
    if (!clickable) {
      return html`<div class="bar-compliance-status ${met ? "met" : "unmet"}">
        <span class="mark">${met ? "✓" : "✗"}</span>
        <span class="text">${text}</span>
      </div>`;
    }
    return html`<div
      class=${clickable.class}
      role="button"
      tabindex="0"
      @click=${clickable.click}
      @keydown=${clickable.keydown}
    >
      <span class="mark">${met ? "✓" : "✗"}</span>
      <span class="text">${text}</span>
    </div>`;
  }

  // Self-explanatory per-state transition line, state name ADJACENT to the
  // count so it reads unambiguously as "this state, entered N times, avg M per
  // visit". Breakdown: stateKey = the row's state. Specific: label from
  // tracked_states (1 → its name; several → "tracked states"). Renders
  // "on — 2 visits · avg 5 min"; drops the "— …" tail when the state is unknown
  // (specific mode with no tracked_states) so it never dangles a bare count.
  _transitionLine(attrs, stateKey) {
    const counts = attrs.counts || {};
    const avg = attrs.avg_duration_seconds || {};
    const sourceId = attrs.source_entity;
    let count;
    let avgSecs;
    let label;
    if (stateKey != null) {
      count = counts[stateKey];
      avgSecs = avg[stateKey];
      label = this._formatTrackedState(sourceId, stateKey);
    } else {
      const keys = Object.keys(counts);
      count = keys.reduce((n, k) => n + (counts[k] || 0), 0);
      // Visit-weighted avg across ALL counted states = Σ(avg·count) / Σcount
      // (total time in the set / total visits), not an arbitrary single state's
      // avg. null only when there are no visits at all (count 0) — a genuine 0.0
      // avg (sub-second flaps rounding to 0) is reported as 0, not hidden.
      const totSecs = keys.reduce(
        (n, k) => n + (avg[k] != null ? avg[k] * (counts[k] || 0) : 0),
        0
      );
      avgSecs = count > 0 ? totSecs / count : null;
      const tracked = Array.isArray(attrs.tracked_states)
        ? attrs.tracked_states
        : null;
      if (tracked && tracked.length === 1)
        label = this._formatTrackedState(sourceId, tracked[0]);
      else if (tracked && tracked.length > 1)
        label = t(this.hass, "tracked_states_group");
      else label = null;
    }
    if (count == null || count === 0) return nothing;
    const visits = visitsText(this.hass, count);
    const avgTxt =
      avgSecs != null
        ? ` · ${t(this.hass, "avg_per_visit", {
            duration: fmtDuration(avgSecs, this.hass),
          })}`
        : "";
    // State name adjacent to the count. No label (specific mode, no tracked
    // states) → plain "N visits", never a dangling bare count.
    return html`<div class="transitions">
      ${label != null
        ? t(this.hass, "transition_state", { state: label, visits })
        : visits}${avgTxt}
    </div>`;
  }

  // ---------------------------------------------------------------------------
  // Shared header: tracked state(s) + compliance target, stated once. Used by
  // the bars and pie views so both carry the same context line(s).
  // ---------------------------------------------------------------------------
  _metaHeader(a) {
    const tracked = a.tracked_states;
    const threshold = a.target_threshold;
    const trackedLine =
      Array.isArray(tracked) && tracked.length
        ? html`<div class="bars-note">
            ${t(
              this.hass,
              tracked.length > 1 ? "tracked_states_line" : "tracked_state_line",
              {
                states: sortStates(tracked)
                  .map((st) => this._formatTrackedState(a.source_entity, st))
                  .join(", "),
              }
            )}
          </div>`
        : nothing;
    return html`${trackedLine}${threshold != null
      ? html`<div class="bars-note">
          ${t(this.hass, "compliance_target", { threshold })}
        </div>`
      : nothing}`;
  }

  // One donut column: caption on top, then the donut+legend group. With
  // beside=true (solo chart) the legend sits to the RIGHT of the donut; else
  // (two charts side-by-side) it stacks BELOW. legendItems: [{color,label,value}].
  _pieColumn(caption, paths, legendItems, beside = false) {
    return html`
      <div class="pie-chart">
        ${caption}
        <div class="pie-body${beside ? " beside" : ""}">
          ${this._pieSvg(paths)}
          <div class="legend">
            ${legendItems.map(
              (i) => html`<div class="legend-item">
                <span class="legend-swatch" style="background:${i.color}"></span>
                <div class="legend-text">
                  <span class="legend-label" title="${i.label}">${i.label}</span>
                  ${i.value != null
                    ? html`<span class="legend-value">${i.value}</span>`
                    : nothing}
                </div>
              </div>`
            )}
          </div>
        </div>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Compliance gauge: a single-value donut reading the aggregate
  // compliance_percent against the target threshold. Arc length = the score;
  // arc color = green when met, red when under. The REMAINDER is the same hue
  // faded (~0.18 opacity), NOT grey — grey would collide with the state pie's
  // no-data grey, and the remainder is "not-yet-target time", not an alarm.
  // Center prints the % (arc-colored) + a pass/fail glyph; no legend (the
  // number is the legend). Opt-in (config.compliance_pie); shown only with a
  // numeric threshold (met/unmet is undefined without one). Never blank:
  // full solid ring at 100%, full faint ring at 0%.
  // ---------------------------------------------------------------------------
  _renderComplianceGauge(a) {
    const pct = a.compliance_percent;
    const threshold = a.target_threshold;
    // No score, or no threshold to score against → nothing meaningful to gauge.
    // (target_states can be set without a threshold; met/unmet needs the number.)
    if (pct == null || threshold == null) return nothing;
    const met = Number(pct) >= Number(threshold);
    const p = Math.max(0, Math.min(100, Number(pct)));
    const compColor = met
      ? "var(--success-color, #4caf50)"
      : "var(--error-color, #f44336)";
    // Remainder = same hue, faded. color-mix keeps it theme-safe and always the
    // arc's own hue, so a passing gauge never shows a second alarm color.
    const faint = `color-mix(in srgb, ${compColor} 18%, transparent)`;
    const cx = 50, cy = 50, r = 40, inner = 24;
    // A ~0-area slice can't paint an arc, so at the extremes draw ONE full ring:
    // solid arc-color at 100%, faint at 0%. Mid-range draws the two arcs.
    let paths;
    if (p >= 99.95) {
      paths = [{ d: this._ring(cx, cy, r, inner), color: compColor, evenodd: true }];
    } else if (p <= 0.05) {
      paths = [{ d: this._ring(cx, cy, r, inner), color: faint, evenodd: true }];
    } else {
      const a0 = -Math.PI / 2;
      const a1 = a0 + (p / 100) * 2 * Math.PI;
      paths = [
        { d: this._arc(cx, cy, r, inner, a0, a1), color: compColor, evenodd: false },
        { d: this._arc(cx, cy, r, inner, a1, a0 + 2 * Math.PI), color: faint, evenodd: false },
      ];
    }
    // No legend, no target line here — _metaHeader already states the target
    // once for the whole card, and the center number + glyph carry meaning.
    return html`
      <div class="pie-chart">
        <div class="frame-picker">${t(this.hass, "compliance")}</div>
        <div class="pie-body">
          ${this._pieSvg(paths, {
            value: `${Math.round(p)}%`,
            glyph: met ? "✓" : "✗",
            color: compColor,
          })}
        </div>
      </div>
    `;
  }

  // Specific mode: one slice per TRACKED STATE from the sensor's tracked-only
  // breakdown_seconds (each its own deterministic color, same as all-states),
  // plus derived filler slices so the set sums to 100:
  //   other   = window_seconds - in-state total - no-data
  //   no-data = unaccounted_seconds  ("No data" past window / "In progress")
  // Never blank at 0% in-state, never mislabels absence of data as a non-tracked
  // state. Falls back to a single summed "in-state" slice when breakdown_seconds
  // is absent (older backend / staged deploy). Shared by the pie and the stacked
  // bar. Returns [{state, secs, pct, color, derived?}]; NOT dust-filtered (each
  // caller filters as it needs).
  // All-states stacked-bar slices: one segment per observed state (each enriched
  // with visit count + avg-duration), plus a derived "No data"/"In progress" tail
  // for uncomputed time. On long frames (last_7_days, last_30_days) that tail is
  // the window portion predating our recorded history ("No data"); on the current
  // frame it's a transient open-state lag ("In progress"). Every state is tracked
  // here, so there is no non-tracked "other" — only states + the gap. Percentages
  // are of window_seconds so the bar sums to 100. Returns [{state, secs, pct,
  // color, count?, avg?, derived?}]; NOT dust-filtered (caller filters).
  _breakdownSlices(a) {
    const bs = a.breakdown_seconds || {};
    const bp = a.breakdown_pct || {};
    const counts = a.counts || {};
    const avgs = a.avg_duration_seconds || {};
    const ws = Number(a.window_seconds) || 0;
    const gap = Math.max(0, Number(a.unaccounted_seconds) || 0);
    const inSecs = Object.values(bs).reduce((n, v) => n + (Number(v) || 0), 0);
    const denom = ws > 0 ? ws : inSecs + gap;
    const pctOf = (secs) => (denom > 0 ? (secs / denom) * 100 : null);
    const slices = Object.keys(bs)
      .map((state) => ({
        state,
        secs: Number(bs[state]) || 0,
        pct: bp[state] != null ? bp[state] : pctOf(Number(bs[state]) || 0),
        color: stateColor(state),
        count: counts[state] != null ? counts[state] : null,
        avg: avgs[state] != null ? avgs[state] : null,
      }))
      // Biggest first, so the table/pie/bars lead with the dominant state and
      // the top-5 cap keeps the states that actually matter.
      .sort((x, y) => y.secs - x.secs);
    if (gap > 10) {
      slices.push({
        state: t(this.hass, "slice_no_data"),
        secs: gap,
        pct: pctOf(gap),
        color: "var(--est-bar-bg)",
        derived: true,
      });
    }
    return slices;
  }

  _specificSlices(a, pick) {
    const ws = Number(a.window_seconds) || 0;
    const gap = Math.max(0, Number(a.unaccounted_seconds) || 0);
    const bs = a.breakdown_seconds;
    const tracked = a.tracked_states || [];
    let inSlices;
    let inSecs;
    if (bs != null) {
      inSlices = tracked
        .map((state) => ({
          state,
          secs: Number(bs[state]) || 0,
          color: stateColor(state),
        }))
        // Biggest first (see _breakdownSlices) — % descending in the table.
        .sort((x, y) => y.secs - x.secs);
      inSecs = inSlices.reduce((n, s) => n + s.secs, 0);
    } else {
      // pick.state is unit-converted to hours by HA (unit-ambiguous); prefer the
      // raw seconds attr.
      inSecs =
        (a.duration_seconds != null ? Number(a.duration_seconds) : Number(pick.state)) || 0;
      // SYNTHETIC slice label — a joined list of the tracked states ("on, off")
      // or "tracked", NOT a real entity state. It is deliberately NOT marked
      // `derived`, so downstream label formatting runs _formatTrackedState on it;
      // formatEntityState can't resolve the joined string, so it falls through to
      // toLabel ("On, Off"), which is the intended display. Don't "fix" this into
      // a single real state — it represents the combined tracked set.
      const label = tracked.join(", ") || t(this.hass, "tracked_slice");
      inSlices = [{ state: label, secs: inSecs, color: stateColor(label) }];
    }
    const other = ws > 0 ? Math.max(0, ws - inSecs - gap) : 0;
    const denom = ws > 0 ? ws : inSecs + other + gap;
    const pctOf = (secs) => (denom > 0 ? (secs / denom) * 100 : null);
    const slices = inSlices.map((s) => ({ ...s, pct: pctOf(s.secs) }));
    slices.push({
      state: t(this.hass, "slice_untracked"),
      secs: other,
      pct: pctOf(other),
      color: "var(--est-bar-bg-alt)",
      derived: true,
    });
    if (gap > 10) {
      slices.push({
        state: t(this.hass, "slice_no_data"),
        secs: gap,
        pct: pctOf(gap),
        color: "var(--est-bar-bg)",
        derived: true, // computed filler, not real occupancy → dust-filterable
      });
    }
    return slices;
  }

  // ---------------------------------------------------------------------------
  // Pie/donut: one donut per selected frame. all-states → every state; specific
  // → in-state vs rest. Deterministic per-state color.
  // ---------------------------------------------------------------------------
  _renderPie(sensors) {
    // One donut per frame. Solo → single donut (legacy legend-beside look);
    // multi → frames stack vertically (one pie below the next), each frame's
    // donut + optional gauge side by side in a .pie-frame row.
    // solo is on the POST-filter count: one frame checked out of many → solo
    // (legend beside, flat), same as a tracker that only has one frame enabled.
    const solo = sensors.length === 1;
    return html`
      ${this._metaHeader(sensors[0]?.attrs || {})}
      <div class="pie-charts">
        ${sensors.map((s) => this._pieColumnFor(s, solo))}
      </div>
    `;
  }

  // Build one frame's donut column + optional compliance gauge. `solo` (single
  // frame) returns a flat column; multi-frame wraps in a .pie-frame row so frames
  // stack vertically. Legend placement is independent of solo (see below).
  _pieColumnFor(pick, solo) {
    const a = pick.attrs || {};
    // all-states reuses _breakdownSlices (sorted, gap-tailed); specific its own.
    let slices = this._isBreakdown(pick)
      ? this._breakdownSlices(a)
      : this._specificSlices(a, pick);
    // Drop sub-second slices (derived filler + real 0-time states) — see
    // EntityStateTrackerCard._visibleSlices.
    slices = EntityStateTrackerCard._visibleSlices(slices);
    const total = slices.reduce((n, s) => n + s.secs, 0) || 1;

    // Build a donut with stacked conic-gradient-free SVG arcs.
    const cx = 50;
    const cy = 50;
    const r = 40;
    const inner = 24;
    let angle = -Math.PI / 2;
    const single = slices.length === 1;
    // Compute each slice as a plain {d, color, evenodd} descriptor, then build
    // the whole <svg> IMPERATIVELY with document.createElementNS below. HA's
    // LitElement prototype exposes no `svg` template tag, and a <path>
    // interpolated into an `html` <svg> is parsed standalone in the HTML
    // namespace → an unknown element that never paints (the "legend shows,
    // arcs don't" bug). createElementNS guarantees the SVG namespace, so the
    // geometry renders; Lit renders a returned Node value in place as-is.
    const paths = slices.map((s) => {
      const frac = s.secs / total;
      // Per-slice tooltip meta (real states enriched with count/avg; derived
      // other/no-data slices carry only duration/pct).
      const count = s.derived ? null : (a.counts || {})[s.state];
      const avg = s.derived ? null : (a.avg_duration_seconds || {})[s.state];
      const tip = {
        label: s.derived
          ? s.state
          : this._formatTrackedState(a.source_entity, s.state),
        secs: s.secs,
        pct: s.pct,
        color: s.color,
        count: count != null ? count : null,
        avg: avg != null ? avg : null,
      };
      // A full-circle slice (only slice, or frac≈1) has coincident arc
      // endpoints → a zero-length, INVISIBLE path. Draw a donut RING (outer
      // circle + inner hole punched via even-odd fill) instead.
      if (single || frac >= 0.9999) {
        return { d: this._ring(cx, cy, r, inner), color: s.color, evenodd: true, tip };
      }
      const a0 = angle;
      const a1 = angle + frac * 2 * Math.PI;
      angle = a1;
      return {
        d: this._arc(cx, cy, r, inner, a0, a1),
        color: s.color,
        evenodd: false,
        tip,
      };
    });

    const incomplete = this._incomplete(a);
    // Opt-in compliance gauge beside the state donut — only when the card asks
    // for it AND the frame has a compliance figure to show.
    const gauge =
      this._config.compliance_pie && a.compliance_percent != null
        ? this._renderComplianceGauge(a)
        : nothing;
    const stateCaption = html`<div class="frame-picker">
      ${frameLabelOf(pick.frame, a)}${incomplete && a.data_start
        ? this._dataSince(a)
        : nothing}
    </div>`;
    // Legend beside the donut whenever the beside slot is free. Frames stack
    // vertically (one .pie-frame row each), so each donut has room beside it
    // regardless of frame count; only a compliance gauge takes that slot.
    const column = html`
      ${this._pieColumn(
        stateCaption,
        paths,
        slices.map((s) => ({
          color: s.color,
          label: s.derived
            ? s.state
            : this._formatTrackedState(a.source_entity, s.state),
          value: html`${fmtDuration(s.secs, this.hass)} · ${fmtPct(s.pct, this.hass)}`,
        })),
        gauge === nothing
      )}
      ${gauge}
    `;
    // Multi-frame: wrap each frame's donut+gauge in a row so the frames stack
    // vertically (one pie below the next) while a frame's own gauge stays beside
    // its donut. Solo keeps the flat .pie-charts row (unchanged look).
    return solo ? column : html`<div class="pie-frame">${column}</div>`;
  }

  // Build the donut <svg> as a real SVG-namespaced DOM node. Every element is
  // created with createElementNS(NS, …) so <path> lands in
  // http://www.w3.org/2000/svg and the browser renders it as geometry. Lit
  // renders a Node child value directly (no re-parsing, no namespace loss),
  // which sidesteps the missing `svg` template tag entirely. Rebuilt each
  // render — cheap (a handful of nodes) and always fresh.
  _pieSvg(paths, center = null) {
    const NS = "http://www.w3.org/2000/svg";
    const el = document.createElementNS(NS, "svg");
    el.setAttribute("class", "pie-svg");
    el.setAttribute("width", "100");
    el.setAttribute("height", "100");
    el.setAttribute("viewBox", "0 0 100 100");
    let hasTip = false;
    for (const p of paths) {
      const path = document.createElementNS(NS, "path");
      path.setAttribute("d", p.d);
      path.setAttribute("fill", p.color);
      if (p.evenodd) path.setAttribute("fill-rule", "evenodd");
      // Hover/tap tooltip: same info + behaviour as the bar segments. Guarded on
      // `p.tip` so the compliance gauge (no tip) stays inert. pointerleave is on
      // the <svg> (below), not per-path — a per-path leave misses when the pointer
      // exits through a transparent gap between slices, leaving the tip stuck.
      if (p.tip) {
        hasTip = true;
        path.style.cursor = "pointer";
        path.addEventListener("pointerenter", (e) => this._hoverTip(e, p.tip));
        path.addEventListener("pointermove", (e) => this._hoverTip(e, p.tip));
        path.addEventListener("click", (e) => this._tapTip(e, p.tip));
      }
      el.appendChild(path);
    }
    if (hasTip) el.addEventListener("pointerleave", (e) => this._leaveTip(e));
    // Optional center label (gauge): a big value + small glyph in the hole.
    if (center) {
      const val = document.createElementNS(NS, "text");
      val.setAttribute("x", "50");
      val.setAttribute("y", center.glyph ? "48" : "50");
      val.setAttribute("text-anchor", "middle");
      val.setAttribute("dominant-baseline", "central");
      val.setAttribute("fill", center.color);
      val.setAttribute("style", "font-size:14px;font-weight:700");
      // Only cap width when the text is long enough to risk spilling past the
      // inner ring ("100%"). textLength on a short string ("0%") stretches it
      // to the full width and wrecks the glyph spacing, so leave those natural.
      if (center.value.length >= 4) {
        val.setAttribute("textLength", "40");
        val.setAttribute("lengthAdjust", "spacingAndGlyphs");
      }
      val.textContent = center.value;
      el.appendChild(val);
      if (center.glyph) {
        const g = document.createElementNS(NS, "text");
        g.setAttribute("x", "50");
        g.setAttribute("y", "64");
        g.setAttribute("text-anchor", "middle");
        g.setAttribute("dominant-baseline", "central");
        g.setAttribute("fill", center.color);
        g.setAttribute("style", "font-size:12px");
        g.textContent = center.glyph;
        el.appendChild(g);
      }
    }
    return el;
  }

  // Full donut RING for a single 100% slice — outer + inner circle as one
  // even-odd path so the inner hole is punched out (an arc path with coincident
  // endpoints would be zero-length and invisible). Two arcs per circle since SVG
  // arcs can't span a full 360°. Returns the `d` string; the caller emits the
  // <path> inline inside the <svg> template (SVG namespace).
  _ring(cx, cy, r, ri) {
    return (
      `M ${cx - r} ${cy} A ${r} ${r} 0 1 1 ${cx + r} ${cy} ` +
      `A ${r} ${r} 0 1 1 ${cx - r} ${cy} Z ` +
      `M ${cx - ri} ${cy} A ${ri} ${ri} 0 1 0 ${cx + ri} ${cy} ` +
      `A ${ri} ${ri} 0 1 0 ${cx - ri} ${cy} Z`
    );
  }

  // SVG donut-segment path between two angles (radians), outer radius r, inner ri.
  _arc(cx, cy, r, ri, a0, a1) {
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const x0 = cx + r * Math.cos(a0);
    const y0 = cy + r * Math.sin(a0);
    const x1 = cx + r * Math.cos(a1);
    const y1 = cy + r * Math.sin(a1);
    const xi1 = cx + ri * Math.cos(a1);
    const yi1 = cy + ri * Math.sin(a1);
    const xi0 = cx + ri * Math.cos(a0);
    const yi0 = cy + ri * Math.sin(a0);
    return (
      `M ${x0} ${y0} A ${r} ${r} 0 ${large} 1 ${x1} ${y1} ` +
      `L ${xi1} ${yi1} A ${ri} ${ri} 0 ${large} 0 ${xi0} ${yi0} Z`
    );
  }

  // ---------------------------------------------------------------------------
  // Table — one narrow table, one row per enabled frame (Frame | Duration | %
  // [| Compliance when a specific target is set]) — the window-level story, same
  // axis as the bars. Duration/% is the tracked total (specific) or the
  // observed-state total = window − gap (all-states).
  // With `show_states` on (OFF by default), each frame row is immediately
  // followed by indented per-state sub-rows in the SAME table — that frame's
  // states drilled down beneath it. States come from the mode's slice builder,
  // capped at 5 per frame (`limit_states`, on unless false) with the rest folded
  // into a "… N more" row.
  // ---------------------------------------------------------------------------
  _renderTable(sensors) {
    const isBreakdown = sensors.some((s) => this._isBreakdown(s));
    const hasCompliance = sensors.some(
      (s) => (s.attrs || {}).compliance_percent != null
    );
    const showStates = !!this._config.show_states;
    return html`
      ${this._metaHeader(sensors[0]?.attrs || {})}
      <table>
        <thead>
          <tr>
            <th class="state-col">${t(this.hass, "column_frame")}</th>
            <th>${t(this.hass, "column_duration")}</th>
            <th>%</th>
            ${hasCompliance ? html`<th>${t(this.hass, "compliance")}</th>` : nothing}
          </tr>
        </thead>
        <tbody>
          ${sensors.map((s) => {
            const stateRows = showStates
              ? this._capSlices(
                  EntityStateTrackerCard._visibleSlices(
                    isBreakdown
                      ? this._breakdownSlices(s.attrs || {})
                      : this._specificSlices(s.attrs || {}, s)
                  )
                )
              : [];
            return html`${this._frameRow(s, hasCompliance)}${this._stateSubRows(
              stateRows,
              hasCompliance,
              (s.attrs || {}).source_entity
            )}`;
          })}
        </tbody>
      </table>
    `;
  }

  // One frame's total row. Total duration/% is the tracked total (specific:
  // duration_seconds/percent) or the observed-state total for all-states
  // (window − unaccounted, so "no data" time is excluded).
  _frameRow(s, hasCompliance) {
    const a = s.attrs || {};
    let secs;
    let pct;
    if (this._isBreakdown(s)) {
      const ws = Number(a.window_seconds) || 0;
      const gap = Math.max(0, Number(a.unaccounted_seconds) || 0);
      secs = Math.max(0, ws - gap);
      pct = ws > 0 ? (secs / ws) * 100 : null;
    } else {
      secs =
        (a.duration_seconds != null ? Number(a.duration_seconds) : Number(s.state)) || 0;
      pct = a.percent;
    }
    const compliance = a.compliance_percent;
    const threshold = a.target_threshold;
    const w = pct == null ? 0 : Math.max(0, Math.min(100, Number(pct)));
    const tint = `color-mix(in srgb, var(--est-accent) 22%, transparent)`;
    const bar =
      w > 0
        ? `linear-gradient(90deg, ${tint} 0 ${w}%, transparent ${w}% 100%)`
        : "none";
    return html`<tr class="frame-row">
      <td class="state-col">
        ${frameLabelOf(s.frame, s.attrs)}${this._incomplete(a) && a.data_start
          ? this._dataSince(a)
          : nothing}
      </td>
      <td class="cell-primary">${fmtDuration(secs, this.hass)}</td>
      <td class="value-cell cell-secondary" style="--cell-bar:${bar}">
        ${fmtPct(pct, this.hass)}
      </td>
      ${hasCompliance
        ? html`<td class="cell-secondary">
            ${compliance != null && threshold != null
              ? html`<span
                    class="compliance-mark"
                    style="color:${Number(compliance) >= Number(threshold)
                      ? "var(--success-color, #4caf50)"
                      : "var(--error-color, #f44336)"}"
                    >${Number(compliance) >= Number(threshold) ? "✓" : "✗"}</span
                  >${fmtPct(compliance, this.hass)}`
              : fmtPct(compliance, this.hass)}
          </td>`
        : nothing}
    </tr>`;
  }

  // Cap a frame's slices at 5 (unless limit_states is explicitly false). The
  // derived tail ("other"/"No data"/"In progress") always stays visible — only
  // real states are capped — so the overflow row folds surplus *states* into one
  // "… (N more)" entry carrying their summed secs/pct, inserted before the tail.
  _capSlices(slices) {
    if (this._config.limit_states === false) return slices;
    const CAP = 5;
    const real = slices.filter((s) => !s.derived);
    const tail = slices.filter((s) => s.derived);
    if (real.length <= CAP) return slices;
    const shown = real.slice(0, CAP);
    const hidden = real.slice(CAP);
    const secs = hidden.reduce((n, s) => n + (Number(s.secs) || 0), 0);
    const pct = hidden.reduce((n, s) => n + (Number(s.pct) || 0), 0);
    return [
      ...shown,
      {
        state: tn(this.hass, "more_states", hidden.length, {
          count: hidden.length,
        }),
        secs,
        pct,
        color: "var(--est-bar-bg-alt)",
        derived: true,
      },
      ...tail,
    ];
  }

  // A frame's state slices → indented sub-rows in the SAME table (a drill-down
  // beneath the frame row). Same three/four columns as the frame row; the state
  // name is indented + swatched so it reads as nested. slices already
  // dust-filtered + capped by the caller.
  _stateSubRows(slices, hasCompliance, sourceId) {
    return slices.map((s) => {
      const { state, secs, pct, color, derived } = s;
      const label = derived
        ? state
        : this._formatTrackedState(sourceId, state);
      const w = pct == null ? 0 : Math.max(0, Math.min(100, Number(pct)));
      const tint = `color-mix(in srgb, ${color} 22%, transparent)`;
      const bar =
        w > 0
          ? `linear-gradient(90deg, ${tint} 0 ${w}%, transparent ${w}% 100%)`
          : "none";
      return html`<tr>
        <td class="state-col">
          <span class="state-cell state-indent"
            ><span class="legend-swatch" style="background:${color}"></span
            >${label}</span
          >
        </td>
        <td class="cell-primary">${fmtDuration(secs, this.hass)}</td>
        <td class="value-cell cell-secondary" style="--cell-bar:${bar}">
          ${fmtPct(pct, this.hass)}
        </td>
        ${hasCompliance ? html`<td></td>` : nothing}
      </tr>`;
    });
  }
}

customElements.define("entity-state-tracker-card", EntityStateTrackerCard);

// --- Card Editor ---
//
// Mirrors the Entity Availability card editor (its proven, browser-tested
// pattern): a vanilla LitElement with hand-rolled inputs + a `_updateConfig`
// that fires `config-changed`, NOT `ha-form`. Same properties/style bootstrap,
// same `.value`/`@change` bindings, same undefined-key stripping. Adapted to
// EST's config keys: entity (tracker), chart, frame (pie/table only), title.

class EntityStateTrackerCardEditor extends LitElement {
  static get properties() {
    return {
      hass: { attribute: false },
      _config: { state: true },
    };
  }

  static get styles() {
    return css`
      .editor-row {
        margin-bottom: 12px;
      }
      .editor-row label {
        display: block;
        font-weight: 500;
        margin-bottom: 4px;
      }
      .editor-row input[type="text"],
      .editor-row select {
        width: 100%;
        padding: 8px;
        border: 1px solid var(--divider-color, #ccc);
        border-radius: 4px;
        box-sizing: border-box;
        background: var(--card-background-color, var(--primary-background-color, #fafafa));
        color: var(--primary-text-color, #212121);
      }
      .editor-hint {
        font-size: 12px;
        color: var(--secondary-text-color, #727272);
        margin-top: 4px;
      }
      .frame-checklist {
        display: flex;
        flex-wrap: wrap;
        gap: 6px 16px;
      }
      .frame-check {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        font-weight: 400;
        margin-bottom: 0;
      }
    `;
  }

  setConfig(config) {
    this._config = config;
  }

  // Frame options for the pie/table frame picker — only frames the chosen
  // tracker actually publishes, so we never offer a window the coordinator
  // isn't computing. Falls back to the full canonical set when no tracker is
  // resolved yet.
  _frameOptions() {
    const frames = new Set(
      trackerFrameSensors(this.hass, this._config?.tracker_id).map(
        (s) => s.frame
      )
    );
    // Also surface any already-checked frame whose sensor has since been disabled
    // in the tracker, so the checkbox stays visible (checked-but-unavailable)
    // instead of silently vanishing on next editor open.
    this._selectedFrames().forEach((f) => frames.add(f));
    if (frames.size > 0)
      return [...frames].sort((a, b) => frameOrderIndex(a) - frameOrderIndex(b));
    return FRAME_ORDER;
  }

  _frameLabelFor(frame) {
    // Localized label for a frame in the editor picker: read any of this
    // tracker's sensors carrying this frame and use its backend frame_label
    // attribute; fall back to the English label (frameLabelOf).
    for (const s of trackerFrameSensors(this.hass, this._config?.tracker_id)) {
      if (s.frame === frame) {
        return frameLabelOf(frame, this.hass.states[s.entity_id]?.attributes);
      }
    }
    return frameLabelOf(frame);
  }

  // Effective selected frames: the multi-select `frames` array, or the legacy
  // single `frame` string (back-compat), else none = all. FRAME_ORDER-normalized.
  _selectedFrames() {
    return selectedFrames(this._config);
  }

  // Toggle one frame in the selection, write it back as `frames`, and drop the
  // legacy `frame` key so a picked card migrates cleanly. Empty selection clears
  // `frames` (undefined → stripped by _updateConfig) = all frames.
  _toggleFrame(f, on) {
    const next = this._selectedFrames().filter((x) => x !== f);
    if (on) next.push(f);
    const ordered = [...next].sort((a, b) => frameOrderIndex(a) - frameOrderIndex(b));
    // One update: write `frames` and drop the legacy `frame` key together.
    this._updateConfig({ frames: ordered.length ? ordered : undefined, frame: undefined });
  }

  // True when the selected tracker has a compliance target — the gauge is
  // meaningless without one, so the checkbox only appears then. Read off any
  // frame sensor's live attrs (target_threshold rides on the duration sensor).
  _hasTarget() {
    return trackerFrameSensors(this.hass, this._config?.tracker_id).some(
      (s) => this.hass?.states?.[s.entity_id]?.attributes?.target_threshold != null
    );
  }

  // True when the selected tracker's SOURCE entity is a domain-group helper (it
  // exposes a non-empty `entity_id` member list). The "show group members"
  // checkbox is meaningless for a single-entity tracker, so it only appears when
  // this holds. Mirrors `_hasTarget()`: resolve source_entity off any frame
  // sensor's live attrs, then check the source's own entity_id attribute.
  _isGroup() {
    const sensors = trackerFrameSensors(this.hass, this._config?.tracker_id);
    const sourceId =
      this.hass?.states?.[sensors[0]?.entity_id]?.attributes?.source_entity;
    const members = this.hass?.states?.[sourceId]?.attributes?.entity_id;
    return Array.isArray(members) && members.length > 0;
  }

  render() {
    if (!this._config) return html``;

    const chart = this._config.chart || "bars";
    const options = trackerOptions(this.hass);
    const tr = (key, vars) => t(this.hass, key, vars);

    return html`
      <div style="padding: 16px;">
        <div class="editor-row">
          <label>${tr("editor_tracker")}</label>
          ${options.length > 0
            ? html`<select
                .value=${this._config.tracker_id || ""}
                @change=${(e) => {
                  const frames = allFramesFor(this.hass, e.target.value);
                  this._updateConfig({
                    tracker_id: e.target.value,
                    frames: frames.length ? frames : undefined,
                    frame: undefined,
                  });
                }}
              >
                <!-- Placeholder (G-06): with no tracker_id, the browser would
                  otherwise show the first tracker as chosen, and picking it
                  would fire no change event. Hidden + disabled: it shows as
                  blank, can't be picked, and makes every real option a
                  change. No text, so nothing to translate. -->
                <option
                  value=""
                  disabled
                  hidden
                  ?selected=${!this._config.tracker_id}
                ></option>
                ${this._config.tracker_id &&
                !options.some((o) => o.trackerId === this._config.tracker_id)
                  ? html`<option value=${this._config.tracker_id} selected>
                      ${tr("editor_tracker_not_found", {
                        id: this._config.tracker_id,
                      })}
                    </option>`
                  : nothing}
                ${options.map(
                  (o) => html`<option
                    value=${o.trackerId}
                    ?selected=${this._config.tracker_id === o.trackerId}
                  >
                    ${o.label}
                  </option>`
                )}
              </select>`
            : html`<div class="editor-hint">
                ${tr("editor_no_trackers")}
              </div>`}
          <div class="editor-hint">
            ${tr("editor_tracker_hint")}
          </div>
        </div>
        <div class="editor-row">
          <label>${tr("editor_chart")}</label>
          <select
            .value=${chart}
            @change=${(e) => this._updateConfig("chart", e.target.value)}
          >
            <option value="bars" ?selected=${chart === "bars"}>${tr("editor_chart_bars")}</option>
            <option value="pie" ?selected=${chart === "pie"}>${tr("editor_chart_pie")}</option>
            <option value="table" ?selected=${chart === "table"}>${tr("editor_chart_table")}</option>
          </select>
        </div>
        <div class="editor-row">
          <label>${tr("editor_frames")}</label>
          <div class="frame-checklist">
            ${this._frameOptions().map((f) => {
              const on = this._selectedFrames().includes(f);
              return html`<label class="frame-check">
                <input
                  type="checkbox"
                  ?checked=${on}
                  @change=${(e) => this._toggleFrame(f, e.target.checked)}
                />
                ${this._frameLabelFor(f)}
              </label>`;
            })}
          </div>
          <div class="editor-hint">
            ${tr("editor_frames_hint")}
          </div>
        </div>
        ${chart === "pie" && this._hasTarget()
          ? html`<div class="editor-row">
              <label>
                <input
                  type="checkbox"
                  ?checked=${!!this._config.compliance_pie}
                  @change=${(e) =>
                    this._updateConfig(
                      "compliance_pie",
                      e.target.checked || undefined
                    )}
                />
                ${tr("editor_compliance_pie")}
              </label>
              <div class="editor-hint">
                ${tr("editor_compliance_pie_hint")}
              </div>
            </div>`
          : nothing}
        ${this._isGroup()
          ? html`<div class="editor-row">
              <label>
                <input
                  type="checkbox"
                  ?checked=${!!this._config.show_group_members}
                  @change=${(e) =>
                    this._updateConfig(
                      "show_group_members",
                      e.target.checked || undefined
                    )}
                />
                ${tr("editor_group_members")}
              </label>
              <div class="editor-hint">
                ${tr("editor_group_members_hint")}
              </div>
            </div>`
          : nothing}
        ${chart === "table"
          ? html`<div class="editor-row">
              <label>
                <input
                  type="checkbox"
                  ?checked=${!!this._config.show_states}
                  @change=${(e) =>
                    this._updateConfig(
                      "show_states",
                      e.target.checked || undefined
                    )}
                />
                ${tr("editor_show_states")}
              </label>
              <div class="editor-hint">
                ${tr("editor_show_states_hint")}
              </div>
            </div>`
          : nothing}
        ${chart === "table" && this._config.show_states
          ? html`<div class="editor-row">
              <label>
                <input
                  type="checkbox"
                  ?checked=${this._config.limit_states !== false}
                  @change=${(e) =>
                    this._updateConfig(
                      "limit_states",
                      e.target.checked ? undefined : false
                    )}
                />
                ${tr("editor_limit_states")}
              </label>
              <div class="editor-hint">
                ${tr("editor_limit_states_hint")}
              </div>
            </div>`
          : nothing}
        <div class="editor-row">
          <label>${tr("editor_title")}</label>
          <input
            type="text"
            .value=${this._config.title || ""}
            @input=${(e) =>
              this._updateConfig("title", e.target.value || undefined)}
            placeholder=${tr("editor_title_placeholder")}
          />
        </div>
      </div>
    `;
  }

  // key,value for one field, or a patch object for several at once (undefined
  // values are stripped either way).
  _updateConfig(key, value) {
    if (!this._config) return;
    const patch = typeof key === "object" ? key : { [key]: value };
    const newConfig = { ...this._config, ...patch };
    Object.keys(newConfig).forEach((k) => {
      if (newConfig[k] === undefined) delete newConfig[k];
    });
    this._config = newConfig;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: this._config },
        bubbles: true,
        composed: true,
      })
    );
  }
}

customElements.define(
  "entity-state-tracker-card-editor",
  EntityStateTrackerCardEditor
);
