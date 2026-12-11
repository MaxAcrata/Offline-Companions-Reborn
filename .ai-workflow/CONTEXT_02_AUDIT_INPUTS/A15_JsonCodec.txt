using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace MartinBridge.Http
{
    // Explicit JSON only: no reflection, object construction or polymorphic deserialization.
    public static class JsonCodec
    {
        // Encoder bound for perception observation arrays (and any List<object> we emit).
        private const int MaxArrayItems = 32;

        public static string Encode(object value)
        {
            var b = new StringBuilder(); Write(b, value); return b.ToString();
        }
        private static void Write(StringBuilder b, object value)
        {
            if (value == null) { b.Append("null"); return; }
            if (value is string s) { Quote(b, s); return; }
            if (value is bool flag) { b.Append(flag ? "true" : "false"); return; }
            if (value is IDictionary<string, object> map)
            {
                b.Append('{'); bool first = true;
                foreach (var pair in map) { if (!first) b.Append(','); first = false; Quote(b, pair.Key); b.Append(':'); Write(b, pair.Value); }
                b.Append('}'); return;
            }
            // Concrete list type used by perception observations (empty and nested maps).
            // No reflection / IEnumerable<object> walk of arbitrary types.
            if (value is List<object> list)
            {
                if (list.Count > MaxArrayItems)
                    throw new ArgumentException("Unsupported JSON primitive");
                b.Append('[');
                for (int i = 0; i < list.Count; i++)
                {
                    if (i > 0) b.Append(',');
                    Write(b, list[i]);
                }
                b.Append(']');
                return;
            }
            if (value is float f && (float.IsNaN(f) || float.IsInfinity(f)) || value is double d && (double.IsNaN(d) || double.IsInfinity(d)))
            { b.Append("null"); return; }
            if (value is float || value is double || value is int || value is long)
            { b.Append(Convert.ToString(value, CultureInfo.InvariantCulture)); return; }
            throw new ArgumentException("Unsupported JSON primitive");
        }
        private static void Quote(StringBuilder b, string text)
        {
            b.Append('"');
            foreach (char c in text)
            {
                switch (c)
                {
                    case '"': b.Append("\\\""); break;
                    case '\\': b.Append("\\\\"); break;
                    case '\n': b.Append("\\n"); break;
                    case '\r': b.Append("\\r"); break;
                    case '\t': b.Append("\\t"); break;
                    default:
                        if (c < 32 || char.IsSurrogate(c)) b.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                        else b.Append(c);
                        break;
                }
            }
            b.Append('"');
        }
        public static bool TryCommand(string json, out string command, out string requestId)
        {
            command = null; requestId = null;
            try
            {
                int p = 0; White(json, ref p); Need(json, ref p, '{'); White(json, ref p);
                var keys = new HashSet<string>(StringComparer.Ordinal);
                if (p < json.Length && json[p] == '}') return false;
                while (true)
                {
                    string key = ReadString(json, ref p); White(json, ref p); Need(json, ref p, ':'); White(json, ref p);
                    string val = ReadString(json, ref p);
                    if (!keys.Add(key)) return false;
                    if (key == "command") command = val;
                    else if (key == "client_request_id")
                    {
                        if (!Guid.TryParseExact(val, "D", out Guid id)) return false;
                        requestId = id.ToString("D");
                    }
                    else return false;
                    White(json, ref p);
                    if (p < json.Length && json[p] == ',') { p++; White(json, ref p); continue; }
                    Need(json, ref p, '}'); break;
                }
                White(json, ref p); return p == json.Length && command != null;
            }
            catch (FormatException) { return false; }
        }
        private static void White(string s, ref int p) { while (p < s.Length && (s[p] == ' ' || s[p] == '\t' || s[p] == '\r' || s[p] == '\n')) p++; }
        private static void Need(string s, ref int p, char c) { if (p >= s.Length || s[p++] != c) throw new FormatException(); }
        private static string ReadString(string s, ref int p)
        {
            Need(s, ref p, '"'); var b = new StringBuilder();
            while (p < s.Length)
            {
                char c = s[p++];
                if (c == '"') return b.ToString();
                if (c < 32) throw new FormatException();
                if (c != '\\') { b.Append(c); continue; }
                if (p >= s.Length) throw new FormatException();
                switch (s[p++])
                {
                    case '"': b.Append('"'); break;
                    case '\\': b.Append('\\'); break;
                    case '/': b.Append('/'); break;
                    case 'b': b.Append('\b'); break;
                    case 'f': b.Append('\f'); break;
                    case 'n': b.Append('\n'); break;
                    case 'r': b.Append('\r'); break;
                    case 't': b.Append('\t'); break;
                    case 'u':
                        if (p + 4 > s.Length || !ushort.TryParse(s.Substring(p, 4), NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture, out ushort code)) throw new FormatException();
                        b.Append((char)code); p += 4; break;
                    default: throw new FormatException();
                }
            }
            throw new FormatException();
        }
        public static Dictionary<string, object> Map(params object[] pairs)
        {
            var d = new Dictionary<string, object>();
            for (int i = 0; i < pairs.Length; i += 2) d.Add((string)pairs[i], pairs[i + 1]);
            return d;
        }
        public static string Error(string code) => Encode(Map("api_version", "1", "error", Map("code", code, "message", code)));
    }
}
