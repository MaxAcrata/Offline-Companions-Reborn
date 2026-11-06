using System;
using System.Text;

namespace MartinBridge.Http
{
    public sealed class ApiRouter
    {
        private readonly HttpOptions _options;
        private readonly HttpCommandStore _store;
        private readonly string _version;
        private static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
        public ApiRouter(HttpOptions options, HttpCommandStore store, string version) { _options = options.Copy(); _store = store; _version = version; }
        public ApiReply Route(string method, string path, string authorization, string contentType, byte[] body)
        {
            if (!_options.Authorize(authorization)) return ApiReply.Error(401, "unauthorized");
            if (path.Length > 256) return ApiReply.Error(400, "invalid_path");
            bool get = path == "/v1/health" || path == "/v1/state" || ValidCommandPath(path);
            bool post = path == "/v1/commands";
            if (!get && !post) return ApiReply.Error(404, "route_not_found");
            if (method != (get ? "GET" : "POST")) return new ApiReply(405, JsonCodec.Error("method_not_allowed"), get ? "GET" : "POST");
            if (body.Length > _options.BodyMaxBytes) return ApiReply.Error(413, "body_too_large");
            if (get)
            {
                if (body.Length != 0) return ApiReply.Error(400, "unexpected_body");
                if (path == "/v1/health") return _store.Health(_version);
                if (path == "/v1/state") return _store.State();
                return _store.Get(path.Substring("/v1/commands/".Length));
            }
            if (!ValidContentType(contentType)) return ApiReply.Error(415, "unsupported_media_type");
            try
            {
                if (!JsonCodec.TryCommand(Utf8.GetString(body), out string command, out string requestId)) return ApiReply.Error(400, "invalid_json");
                return _store.Enqueue(command, requestId);
            }
            catch (DecoderFallbackException) { return ApiReply.Error(400, "invalid_utf8"); }
        }
        private static bool ValidCommandPath(string path)
        {
            const string prefix = "/v1/commands/";
            if (!path.StartsWith(prefix, StringComparison.Ordinal) || path.Length == prefix.Length) return false;
            for (int i = prefix.Length; i < path.Length; i++) if (!(path[i] >= 'a' && path[i] <= 'z' || path[i] >= '0' && path[i] <= '9' || path[i] == '-')) return false;
            return true;
        }
        private static bool ValidContentType(string value)
        {
            if (value == null) return false;
            string[] parts = value.Split(';');
            return parts[0].Trim().Equals("application/json", StringComparison.OrdinalIgnoreCase)
                && (parts.Length == 1 || parts.Length == 2 && parts[1].Trim().Equals("charset=utf-8", StringComparison.OrdinalIgnoreCase));
        }
    }
}
