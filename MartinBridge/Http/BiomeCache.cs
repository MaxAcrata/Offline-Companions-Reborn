using System;

namespace MartinBridge.Http
{
    /// <summary>
    /// Bounded memo for one entity's biome read. UNKNOWN-first and pure: the
    /// caller supplies the entity identity, the clock and the position, so the
    /// automatic checks can drive it without Unity.
    ///
    /// The memo is keyed by entity identity, not by role: a new binding or a
    /// replaced companion instance can never inherit the previous entity's
    /// biome. A hit requires BOTH the freshness window AND immobility, so a
    /// moving entity is re-read on every publication.
    /// </summary>
    public sealed class BiomeCache
    {
        public const float TtlSeconds = 1f;
        public const float MoveMeters = 2f;

        private string _key;
        private string _value;
        private float _at;
        private float _x;
        private float _z;
        private bool _valid;

        public void Reset()
        {
            _key = null;
            _value = null;
            _at = 0f;
            _x = 0f;
            _z = 0f;
            _valid = false;
        }

        /// <summary>True when the memo may be reused for this entity.</summary>
        public bool TryGet(string entityKey, float now, float x, float z, out string value)
        {
            value = null;
            if (!_valid || !string.Equals(_key, entityKey, StringComparison.Ordinal)) return false;
            if (now - _at >= TtlSeconds) return false;
            float dx = x - _x;
            float dz = z - _z;
            if (dx * dx + dz * dz >= MoveMeters * MoveMeters) return false;
            value = _value;
            return true;
        }

        public void Store(string entityKey, float now, float x, float z, string value)
        {
            _key = entityKey;
            _value = value;
            _at = now;
            _x = x;
            _z = z;
            _valid = true;
        }
    }
}
