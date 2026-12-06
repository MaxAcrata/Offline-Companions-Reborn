"""MARTIN-CREATURE-IDENTIFICATION-01: local versioned creature catalog.

Species knowledge for Martin's opponent identification in Meadows / Black
Forest. This module is REFERENCE DATA only: knowledge about a species must
never be presented as an observation of a particular creature. Live
identification is possible only through validated telemetry of the installed
build (see ``target_contract`` notes in the task report) and exact, verified
aliases — no fuzzy matching, no LLM guessing.

Data provenance (installed Valheim 1.0.31, network version 42, r2modman
profile New):
- Prefab names were observed in the live game log (``Spawned X`` lines and
  the MartinBridge.A15 ``species map`` diagnostics, 2026-11-27):
  Boar, Neck, Greyling, Greydwarf, Greydwarf_Shaman, Greydwarf_Elite, Bjorn,
  Deer, Troll/Ghost/Skeleton/Serpent/Blob/Wraith/Lox/Deathsquito/Wolf per the
  A15 audited map (commit 52ee388 source ``PerceptionValues.SpeciesCode``).
- Russian display names marked ``ru_verified=True`` were observed as
  ``m_name`` strings in this machine's BepInEx logs (OCR ``[Loot] ... what
  NAME dropped`` / audit target_name): Грейдворф, Грейдворф-шаман, Грейлинг,
  Никс, Скелет. The game language is Russian; the raw name may also arrive
  as an UNTRANSLATED localization token ("$enemy_greydwarf" was observed in
  a real /react payload on 2026-11-27).
- Russian names with ``ru_verified=False`` come from the official RU wiki
  documentation and MUST be confirmed in-game before being treated as
  observed data; the wiki does not document version drift for them.
- Star/health/damage rules: https://valheim.weirdgloop.org/w/Creatures and
  /w/Creature_stars (0/1/2 stars; x2/+50% and x3/+100%). Never-starred list
  includes Greyling, Ghost, Blob, Wraith, Serpent, Deathsquito, Lox; Boar and
  Neck are 0%-star within 800 m of world center; Troll and Greydwarf Brute
  are 0%-star within 2000 m.
"""

from __future__ import annotations

from dataclasses import dataclass

CATALOG_VERSION = "creature-catalog-01"
GAME_VERSION_VERIFIED = "1.0.31"  # network version 42, observed in game log


# --- star rules (standard game rules, NOT measured instance properties) -----

# Displayed stars 0/1/2 correspond to the internal creature level 0/1/2
# (the game draws one star per level point for starred spawns). The mapping
# is asserted only for standard spawns; unknown level values are surfaced
# explicitly and never clamped.
STARS_MAX_STANDARD = 2

#: level -> (max health multiplier, base damage multiplier, damage wording)
STAR_MULTIPLIERS: dict[int, tuple[str, str, str]] = {
    0: ("x1", "x1", "стандартные"),
    1: (
        "x2",
        "x1.5",
        "вдвое больше максимального здоровья и наполовину выше базовый урон",
    ),
    2: ("x3", "x2", "втрое больше максимального здоровья и вдвое выше базовый урон"),
}

STARS_WORD_RU = {0: "обычный", 1: "однозвёздный", 2: "двухзвёздный"}
STARS_WORD_RU_F = {0: "обычная", 1: "однозвёздная", 2: "двухзвёздная"}


@dataclass(frozen=True)
class StarsInfo:
    """Standard-rule description of a star tier; UNKNOWN when not verifiable."""

    stars: int | None  # None = UNKNOWN (missing field, never 0★)

    @property
    def word_ru(self) -> str | None:
        if self.stars is None or self.stars not in STAR_MULTIPLIERS:
            return None
        return STARS_WORD_RU[self.stars]

    @property
    def is_known(self) -> bool:
        return self.stars in STAR_MULTIPLIERS

    def standard_rules_ru(self) -> str | None:
        """Reference wording: standard rules, not a measurement of an instance."""
        info = STAR_MULTIPLIERS.get(self.stars or -1)
        return info[2] if info else None


def stars_from_level(level: object, naturally_starred: bool | None) -> StarsInfo:
    """Map an AUTHORITATIVE level field to stars without clamping.

    ``level`` must come from validated game telemetry. Anything that is not
    a plain int of 0..2 is UNKNOWN, even when it looks numeric (modded
    levels > 2 have no standard multiplier policy verified for this build).
    A species that never spawns starred (naturally_starred=False) reporting a
    positive level is a data conflict -> UNKNOWN (do not reinterpret it).
    """
    if type(level) is not int or level < 0:
        return StarsInfo(None)
    if level > STARS_MAX_STANDARD:
        return StarsInfo(None)  # nonstandard modded value: explicit UNKNOWN
    if naturally_starred is False and level > 0:
        return StarsInfo(None)  # conflicts with verified species capability
    return StarsInfo(level)


# --- catalog -----------------------------------------------------------------


@dataclass(frozen=True)
class CreatureEntry:
    species_id: str
    prefab_id: str  # canonical prefab base name verified on the installed build
    aliases: tuple[str, ...]  # exact verified alias forms (EN/RU/raw tokens)
    en_name: str
    ru_name: str
    ru_verified: bool  # True only when observed in this install's logs
    biomes: tuple[str, ...]
    naturally_starred: bool | None  # None = not verified for this build
    near_center_no_stars_m: int | None  # radius where star chance is 0%
    threat_ru: str  # qualitative; never a promised combat outcome
    aggressive_species: bool  # species tendency, not instance hostility
    source: str
    game_version: str


CREATURES: tuple[CreatureEntry, ...] = (
    # --- Meadows ---
    CreatureEntry(
        species_id="boar",
        prefab_id="Boar",
        aliases=("Boar", "$enemy_boar", "boar", "Вепрь", "вепрь", "Кабан", "кабан"),
        en_name="Boar",
        ru_name="Вепрь",
        ru_verified=False,  # not yet observed in local logs (wiki-sourced)
        biomes=("Meadows",),
        naturally_starred=True,
        near_center_no_stars_m=800,
        threat_ru="обычно атакует из стада; опасна прежде всего толпа, а не одна особь",
        aggressive_species=True,
        source=(
            "weirdgloop Creatures/Meadows; prefab observed: Spawned Boar (2026-11-27)"
        ),
        game_version=GAME_VERSION_VERIFIED,
    ),
    CreatureEntry(
        species_id="neck",
        prefab_id="Neck",
        aliases=("Neck", "$enemy_neck", "neck", "Никс", "никс"),
        en_name="Neck",
        ru_name="Никс",
        ru_verified=True,  # "[Loot] what Никс dropped" (New profile log)
        biomes=("Meadows",),
        naturally_starred=True,
        near_center_no_stars_m=800,
        threat_ru="мелкая ночная тварь у воды; сама по себе слабая",
        aggressive_species=True,
        source="weirdgloop Creatures; prefab observed: Spawned Neck x 4 (2026-11-27)",
        game_version=GAME_VERSION_VERIFIED,
    ),
    CreatureEntry(
        species_id="greyling",
        prefab_id="Greyling",
        aliases=("Greyling", "$enemy_greyling", "greyling", "Грейлинг", "грейлинг"),
        en_name="Greyling",
        ru_name="Грейлинг",
        ru_verified=True,  # "[Loot] what Грейлинг dropped" (New profile log)
        biomes=("Meadows",),
        naturally_starred=False,  # Creature_stars: never starred
        near_center_no_stars_m=None,
        threat_ru="мелкий предвестник грейдворфов; слаб поодиночке, обходит огонь",
        aggressive_species=True,
        source="weirdgloop Creatures/Creature_stars; species map Greyling=>greyling",
        game_version=GAME_VERSION_VERIFIED,
    ),
    # --- Black Forest ---
    CreatureEntry(
        species_id="greydwarf",
        prefab_id="Greydwarf",
        aliases=(
            "Greydwarf",
            "$enemy_greydwarf",
            "greydwarf",
            "Грейдворф",
            "грейдворф",
            "Грей dwarf",  # observed mixed form (target_name, EVENT-AUDIT-01)
        ),
        en_name="Greydwarf",
        ru_name="Грейдворф",
        ru_verified=True,  # "[Loot] what Грейдворф dropped" (New profile log)
        biomes=("Black Forest",),
        naturally_starred=True,
        near_center_no_stars_m=None,
        threat_ru="базовая угроза Чёрного леса; берёт числом и луками",
        aggressive_species=True,
        source=(
            "weirdgloop Creatures; species map/Spawned Greydwarf; target_name observed"
        ),
        game_version=GAME_VERSION_VERIFIED,
    ),
    CreatureEntry(
        species_id="greydwarf_brute",
        prefab_id="Greydwarf_Elite",
        aliases=(
            "Greydwarf_Elite",
            "Greydwarf Brute",
            "$enemy_greydwarfelite",
            "greydwarf_elite",
            "Грейдворф-громила",
            "грейдворф-громила",
        ),
        en_name="Greydwarf Brute",
        ru_name="Грейдворф-громила",
        ru_verified=False,  # prefab verified; exact RU form not observed yet
        biomes=("Black Forest",),
        naturally_starred=True,  # not on the never-starred list (zone rule below)
        near_center_no_stars_m=2000,
        threat_ru="тяжеловооружённый грейдворф: много здоровья, сильный размах",
        aggressive_species=True,
        source=(
            "weirdgloop Creatures/Black Forest/Creature_stars; "
            "Spawned Greydwarf_Elite x 1 (log 11/22)"
        ),
        game_version=GAME_VERSION_VERIFIED,
    ),
    CreatureEntry(
        species_id="greydwarf_shaman",
        prefab_id="Greydwarf_Shaman",
        aliases=(
            "Greydwarf_Shaman",
            "Greydwarf Shaman",
            "$enemy_greydwarfshaman",
            "greydwarf_shaman",
            "Грейдворф-шаман",
            "грейдворф-шаман",
        ),
        en_name="Greydwarf Shaman",
        ru_name="Грейдворф-шаман",
        ru_verified=True,  # "[Loot] what Грейдворф-шаман dropped" (New profile log)
        biomes=("Black Forest",),
        naturally_starred=True,
        near_center_no_stars_m=None,
        threat_ru="лечит союзников и бьёт отравлением; приоритетная цель, а не танк",
        aggressive_species=True,
        source="weirdgloop Creatures; Spawned Greydwarf_Shaman x 1 (log 11/22)",
        game_version=GAME_VERSION_VERIFIED,
    ),
    CreatureEntry(
        species_id="troll",
        prefab_id="Troll",
        aliases=("Troll", "$enemy_troll", "troll", "Тролль", "тролль"),
        en_name="Troll",
        ru_name="Тролль",
        ru_verified=False,  # A15 map has Troll=>troll; RU form not in local logs
        biomes=("Black Forest", "Mountains"),
        naturally_starred=True,
        near_center_no_stars_m=2000,
        threat_ru="крупный и очень живучий; ломает деревья и камни, бьёт тяжело",
        aggressive_species=True,
        source="weirdgloop Creatures/Black Forest; A15 species map Troll=>troll",
        game_version=GAME_VERSION_VERIFIED,
    ),
    CreatureEntry(
        species_id="skeleton",
        prefab_id="Skeleton",
        aliases=("Skeleton", "$enemy_skeleton", "skeleton", "Скелет", "скелет"),
        en_name="Skeleton",
        ru_name="Скелет",
        ru_verified=True,  # "[Loot] what Скелет dropped" (New profile log)
        biomes=("Black Forest", "Burial Chambers"),
        naturally_starred=True,
        near_center_no_stars_m=None,
        threat_ru="в стаях опасен стрелами; уязвим к дробящему урону",
        aggressive_species=True,
        source="weirdgloop Creatures/Black Forest",
        game_version=GAME_VERSION_VERIFIED,
    ),
    # --- Black Forest dungeons ---
    CreatureEntry(
        species_id="ghost",
        prefab_id="Ghost",
        aliases=("Ghost", "$enemy_ghost", "ghost", "Призрак", "призрак"),
        en_name="Ghost",
        ru_name="Призрак",
        ru_verified=False,  # A15 map has Ghost=>ghost; RU form not observed
        biomes=("Burial Chambers",),
        naturally_starred=False,  # Creature_stars: never starred
        near_center_no_stars_m=None,
        threat_ru="прозрачный атакующий в камерах; режет быстро, но хрупок",
        aggressive_species=True,
        source="weirdgloop Creatures/Black Forest; A15 species map Ghost=>ghost",
        game_version=GAME_VERSION_VERIFIED,
    ),
    CreatureEntry(
        species_id="rancid_remains",
        prefab_id="Skeleton_Poison",
        aliases=(
            "Skeleton_Poison",
            "Rancid Remains",
            "$enemy_rancidremains",
            "rancid_remains",
            "Гнилые останки",
            "гнилые останки",
        ),
        en_name="Rancid Remains",
        ru_name="Гнилые останки",
        ru_verified=False,  # not observed locally; prefab from wiki docs
        biomes=("Black Forest", "Burial Chambers"),
        naturally_starred=True,  # wiki lists 0/1/2-star variants
        near_center_no_stars_m=None,
        threat_ru="ядовитый костяк: бьёт дубиной и отравляет; яд опаснее удара",
        aggressive_species=True,
        source="weirdgloop Rancid_Remains/Creatures (prefab Skeleton_Poison)",
        game_version=GAME_VERSION_VERIFIED,
    ),
    # --- version-dependent availability on this install ---
    CreatureEntry(
        species_id="bear",
        prefab_id="Bjorn",
        aliases=("Bjorn", "Bear", "$enemy_bjorn", "bear", "Медведь", "медведь"),
        en_name="Bear",
        ru_name="Медведь",
        ru_verified=False,  # prefab seen in species map diagnostics; RU name unobserved
        biomes=("Black Forest", "Ashlands"),
        naturally_starred=None,  # availability/star policy NOT verified for 1.0.31
        near_center_no_stars_m=None,
        threat_ru=(
            "очень опасен в ближнем бою; встречен в логах как unknown-вид — "
            "границы поддержки не подтверждены"
        ),
        aggressive_species=True,
        source=(
            "weirdgloop Creatures (Bear); local 'species map Bjorn=>unknown' "
            "(old DLL) — support boundaries unverified"
        ),
        game_version=GAME_VERSION_VERIFIED,
    ),
)

BY_SPECIES_ID: dict[str, CreatureEntry] = {c.species_id: c for c in CREATURES}

#: Explicit Russian count forms for deterministic enemy wording
#: (MARTIN-PERCEPTION-GROUPS-01). Grammar DATA constructed for the catalog —
#: not game observations. Tuple = (accusative-one, «one lower bound»,
#: genitive-plural): «Вижу {one}.» / «Вижу двух {gen-pl}.» /
#: «Вижу как минимум {one-lower}.». Pluralia tantum (rancid_remains) uses its
#: plural «one» form on purpose. Count wording is capped at 16 (the perception
#: contract's observation cap) by the renderer; unknown species have no forms
#: and are never announced.
RU_COUNT_FORMS: dict[str, tuple[str, str, str]] = {
    "boar": ("вепря", "одного вепря", "вепрей"),
    "neck": ("никса", "одного никса", "никсов"),
    "greyling": ("грейлинга", "одного грейлинга", "грейлингов"),
    "greydwarf": ("грейдворфа", "одного грейдворфа", "грейдворфов"),
    "greydwarf_brute": (
        "грейдворфа-громилу",
        "одного грейдворфа-громилу",
        "грейдворф-громил",
    ),
    "greydwarf_shaman": (
        "грейдворфа-шамана",
        "одного грейдворфа-шамана",
        "грейдворф-шаманов",
    ),
    "troll": ("тролля", "одного тролля", "троллей"),
    "skeleton": ("скелета", "одного скелета", "скелетов"),
    "ghost": ("призрака", "одного призрака", "призраков"),
    "rancid_remains": ("гнилые останки", "одни гнилые останки", "гнилых останков"),
    "bear": ("медведя", "одного медведя", "медведей"),
}


def ru_count_forms(entry: CreatureEntry | None) -> tuple[str, str, str] | None:
    """Explicit count forms for a catalog entry; None for unknown species."""
    if entry is None:
        return None
    return RU_COUNT_FORMS.get(entry.species_id)


# Exact-alias index (normalization is casefold + ё→е only; no fuzzy matching).
_ALIAS_INDEX: dict[str, CreatureEntry] = {}
for _entry in CREATURES:
    for _alias in _entry.aliases + (_entry.prefab_id, _entry.en_name, _entry.ru_name):
        _ALIAS_INDEX.setdefault(_alias.casefold().replace("ё", "е"), _entry)


def identify_by_name(name: object) -> CreatureEntry | None:
    """Exact verified-alias lookup of a target/perception NAME string.

    Returns None (UNKNOWN) for anything not byte-exact after case folding —
    a display name is data, not a reliable sole species identifier. Raw
    unlocalized tokens ("$enemy_*") are covered as verified aliases.
    """
    if not isinstance(name, str) or not name.strip():
        return None
    return _ALIAS_INDEX.get(name.strip().casefold().replace("ё", "е"))


def identify_by_prefab(prefab_or_code: object) -> CreatureEntry | None:
    """Exact lookup by canonical prefab name or A15 species_code."""
    if not isinstance(prefab_or_code, str) or not prefab_or_code.strip():
        return None
    value = prefab_or_code.strip()
    head = value.split("(", 1)[0].split(" ", 1)[0]  # Utils.GetPrefabName cut
    for entry in CREATURES:
        if head.casefold() == entry.prefab_id.casefold():
            return entry
    for entry in CREATURES:
        if head.casefold() == entry.species_id:
            return entry
    return None


def star_word(stars: int | None) -> str | None:
    return STARS_WORD_RU.get(stars) if stars in STARS_WORD_RU else None


def hostile_state(details: dict | None, species: CreatureEntry | None) -> str:
    """Three distinct claims — report only what the data can support:

    - "обычно агрессивный вид"     -> catalog knowledge;
    - "этот экземпляр враждебен"   -> requires an authoritative hostility field;
    - "сейчас атакует"             -> requires an authoritative attack state.
    This contract transfers no such fields for the current target, so both
    instance-level properties are UNKNOWN. A tamed boar is never classified
    as an enemy by species alone.
    """
    tendency = (
        "обычно агрессивный вид"
        if species is not None and species.aggressive_species
        else "агрессивность вида не подтверждена"
    )
    return (
        tendency + "; враждебность этого экземпляра не установлена; "
        "факт текущей атаки не установлен"
    )


# --- deterministic target description (reference answers, §7 of the task) ---


def describe_target(
    combat: dict | None,
    *,
    stars: StarsInfo | None = None,
    species: CreatureEntry | None = None,
) -> str:
    """Deterministic Russian answer about the CURRENT opponent.

    Only validated telemetry facts are spoken as observations; catalog
    knowledge stays phrased as standard rules. Stars come from an
    authoritative field only — with the current bridge they are never
    present, so the honest form is «Количество звёзд мне не передано».
    """
    combat = combat if isinstance(combat, dict) else {}
    has_target = combat.get("has_target")
    if has_target is not True:
        return "Актуальных данных о цели сейчас нет."
    name = combat.get("target_name")
    entry = species if species is not None else identify_by_name(name)
    if entry is None:
        shown = name if isinstance(name, str) and name.strip() else None
        if shown is None:
            return (
                "Цель есть, но её имя не передано; вид определить не могу. "
                "Количество звёзд не передано."
            )
        return (
            f"Цель есть, но её точный вид мне не известен (получено имя «{shown}»). "
            "Количество звёзд не передано."
        )
    stars = stars if stars is not None else StarsInfo(None)
    if stars.is_known and entry.naturally_starred is not False:
        if stars.stars == 0:
            return (
                f"Моя текущая цель — {entry.ru_name.lower()} без звёзд. "
                "По стандартным правилам это базовая версия: множителей "
                "звёзд нет."
            )
        word = stars.word_ru
        rules = stars.standard_rules_ru()
        return (
            f"Моя текущая цель — {word} {entry.ru_name.lower()}. "
            f"По стандартным правилам у него {rules}, чем у обычного."
        )
    return f"Моя цель — {entry.ru_name.lower()}. Количество звёзд мне не передано."


def describe_star_rules(stars: int | None) -> str:
    """General reference answer; does not require or imply a current target."""
    if stars not in STAR_MULTIPLIERS:
        return (
            "Стандартные правила: 1★ — вдвое больше максимального здоровья и "
            "наполовину выше базовый урон; 2★ — втрое больше здоровья и вдвое "
            "выше урон. Это правила игры, а не измерение конкретного существа."
        )
    rules = STAR_MULTIPLIERS[stars][2]
    return (
        f"По стандартным правилам {STARS_WORD_RU[stars]} существо имеет {rules} "
        "по сравнению с обычным. Это справочные множители: текущая цель не "
        "подразумевается, а модификаторы мира и мультиплеер в них не входят."
    )
