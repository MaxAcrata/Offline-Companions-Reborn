using System.Collections.Generic;

namespace MartinBridge.Http
{
    // Pure copy into bounded JSON primitives; no Unity/API calls on worker threads.
    public static class TelemetryValues
    {
        public static Dictionary<string, object> Bound(Dictionary<string, object> source, int depth = 0)
        {
            if (source == null || depth > 3) return null;
            var result = new Dictionary<string, object>();
            foreach (var pair in source)
            {
                object value = pair.Value;
                if (value is string text) value = text.Length > 256 ? text.Substring(0, 256) : text;
                else if (value is Dictionary<string, object> map) value = Bound(map, depth + 1);
                else if (!(value == null || value is bool || value is int || value is float || value is double)) value = null;
                result[pair.Key] = value;
            }
            return result;
        }
    }
}
