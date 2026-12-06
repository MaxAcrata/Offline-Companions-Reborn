using Companions;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using UnityEngine;
using MartinBridge.Http;

namespace MartinBridge
{
    /// <summary>
    /// Main-thread read-only surrounding scan for A15. Never mutates AI state.
    /// Call only from Unity main thread (PublishHttpState). Bounded work.
    /// </summary>
    public static class PerceptionProbe
    {
        public const float RadiusM = PerceptionValues.DefaultRadiusM;
        public const int MaxObservations = PerceptionValues.MaxObservations;
        // Soft main-thread budget for one collection (design target ~2 ms).
        public const double BudgetMs = 2.0;

        public static Dictionary<string, object> Capture(
            CompanionSetup observerSetup,
            string companionId,
            string worldUid,
            int sessionEpoch,
            string observedAtUtc)
        {
            if (observerSetup == null || string.IsNullOrEmpty(companionId))
                return PerceptionValues.Unavailable("no_observer");
            try
            {
                Transform observerT = observerSetup.transform;
                if (observerT == null) return PerceptionValues.Unavailable("no_observer");
                Character observer = observerSetup.GetComponent<Character>();
                if (observer == null || observer.IsDead()) return PerceptionValues.Unavailable("observer_invalid");

                Vector3 origin = observerT.position;
                var found = new List<Dictionary<string, object>>();
                bool truncated = false;
                var sw = Stopwatch.StartNew();
                var all = Character.GetAllCharacters();
                if (all == null)
                    return PerceptionValues.Unavailable("character_registry_unavailable");

                foreach (Character c in all)
                {
                    if (sw.Elapsed.TotalMilliseconds > BudgetMs || found.Count >= MaxObservations)
                    {
                        truncated = true;
                        break;
                    }
                    if (c == null || c == observer) continue;
                    if (c.IsDead() || c.IsPlayer()) continue;
                    // Unity fake-null covers destroyed objects.
                    if (!c || !c.gameObject) continue;

                    Vector3 tp = c.transform.position;
                    float dx = tp.x - origin.x;
                    float dz = tp.z - origin.z;
                    float horizontal = Mathf.Sqrt(dx * dx + dz * dz);
                    if (horizontal > RadiusM) continue;

                    string id = StableId(c, companionId);
                    if (string.IsNullOrEmpty(id)) continue;

                    // Canonical prefab id (Utils.GetPrefabName): Boar(Clone) → Boar.
                    string prefabName = null;
                    try { prefabName = Utils.GetPrefabName(c.gameObject); }
                    catch (Exception) { prefabName = c.gameObject != null ? c.gameObject.name : null; }
                    string species = PerceptionValues.SpeciesCode(prefabName);
                    // Bounded session diagnostic: prefabName=>species only (no coords/tokens).
                    LogSpeciesMappingOnce(prefabName, species);

                    bool? hostile = null;
                    try { hostile = BaseAI.IsEnemy(observer, c); }
                    catch (Exception) { hostile = null; }

                    bool? visible = null;
                    try
                    {
                        // MHR_Mover.CanSee adds +1.6 m eye height to both endpoints.
                        // Pass ground positions (documented geometric LOS, not FOV/night).
                        visible = Companions.MHR_Mover.CanSee(observerT.position, c.transform.position);
                    }
                    catch (Exception) { visible = null; }

                    // B-ii enrichment (nullable, UNKNOWN-first). Health getters are
                    // the same Character API already used for the bound companion;
                    // raw level is Character.GetLevel and is normalized to displayed
                    // stars exactly once inside PerceptionValues.Observation.
                    int? rawLevel = null;
                    try { rawLevel = c.GetLevel(); }
                    catch (Exception) { rawLevel = null; }
                    float? health = null;
                    try { health = c.GetHealth(); }
                    catch (Exception) { health = null; }
                    float? maxHealth = null;
                    try { maxHealth = c.GetMaxHealth(); }
                    catch (Exception) { maxHealth = null; }
                    // alerted: no verified Character/BaseAI alerted API is referenced
                    // anywhere in this codebase; publish UNKNOWN (null) instead of
                    // guessing a member name (audit: alerted is a separate state and
                    // never identifies who the creature is attacking).
                    bool? alerted = null;

                    var obs = PerceptionValues.Observation(
                        id, species, alive: true, visible: visible, hostile: hostile,
                        distanceM: horizontal, dx: dx, dz: dz,
                        rawLevel: rawLevel, health: health, maxHealth: maxHealth,
                        alerted: alerted);
                    if (obs != null) found.Add(obs);
                }
                return PerceptionValues.Available(
                    companionId, worldUid, sessionEpoch, observedAtUtc, RadiusM, truncated, found);
            }
            catch (MissingReferenceException) { return PerceptionValues.Unavailable("observer_destroyed"); }
            catch (NullReferenceException) { return PerceptionValues.Unavailable("observer_invalid"); }
            catch (Exception) { return PerceptionValues.Unavailable("collection_error"); }
        }

        private static string StableId(Character c, string companionId)
        {
            try
            {
                int instance = c.GetInstanceID();
                string shortC = companionId.Length > 8 ? companionId.Substring(0, 8) : companionId;
                return shortC + ":" + instance.ToString(System.Globalization.CultureInfo.InvariantCulture);
            }
            catch (Exception) { return null; }
        }

        // Unique "prefab=>species" pairs, max 32 logs per process. No positions/tokens.
        private static readonly HashSet<string> s_loggedSpecies = new HashSet<string>(StringComparer.Ordinal);
        private const int MaxSpeciesLogs = 32;
        private static BepInEx.Logging.ManualLogSource s_speciesLog;

        private static void LogSpeciesMappingOnce(string prefabName, string species)
        {
            try
            {
                if (s_speciesLog == null)
                    s_speciesLog = BepInEx.Logging.Logger.CreateLogSource("MartinBridge.A15");
                string canonical = PerceptionValues.CanonicalPrefabName(prefabName) ?? "";
                string key = canonical + "=>" + species;
                if (s_loggedSpecies.Count >= MaxSpeciesLogs) return;
                if (!s_loggedSpecies.Add(key)) return;
                s_speciesLog.LogInfo("species map " + key);
            }
            catch (Exception) { /* diagnostic must never break collection */ }
        }
    }
}

