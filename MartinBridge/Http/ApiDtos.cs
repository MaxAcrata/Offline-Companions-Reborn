using System;

namespace MartinBridge.Http
{
    public sealed class HttpOptions
    {
        public bool Enabled;
        public string Host = "127.0.0.1";
        public int Port = 8765;
        public string Token = "";
        public int QueueCapacity = 16;
        public int BodyMaxBytes = 4096;
        public bool Valid => Enabled && Host == "127.0.0.1" && Port >= 1024 && Port <= 65535
            && QueueCapacity > 0 && QueueCapacity <= 16 && BodyMaxBytes > 0 && BodyMaxBytes <= 4096 && ValidToken(Token);
        public static bool ValidToken(string token)
        {
            if (token == null || token.Length != 64) return false;
            foreach (char c in token) if (!(c >= '0' && c <= '9' || c >= 'a' && c <= 'f' || c >= 'A' && c <= 'F')) return false;
            return true;
        }
        public bool Authorize(string header)
        {
            const string prefix = "Bearer ";
            if (header == null || !header.StartsWith(prefix, StringComparison.Ordinal) || header.Length != prefix.Length + 64) return false;
            int mismatch = 0;
            for (int i = 0; i < 64; i++) mismatch |= Token[i] ^ header[prefix.Length + i];
            return mismatch == 0;
        }
        public HttpOptions Copy() => new HttpOptions { Enabled = Enabled, Host = Host, Port = Port, Token = Token, QueueCapacity = QueueCapacity, BodyMaxBytes = BodyMaxBytes };
    }
    public sealed class SessionStamp
    {
        public readonly int Epoch;
        public readonly long World;
        public readonly bool Active;
        public SessionStamp(int epoch, long world, bool active) { Epoch = epoch; World = world; Active = active; }
        public bool Same(SessionStamp other) => other != null && Epoch == other.Epoch && World == other.World && Active == other.Active;
    }
    public sealed class PendingCommand
    {
        public readonly string Id;
        public readonly string Command;
        public readonly SessionStamp Session;
        public readonly double Enqueued;
        public PendingCommand(string id, string command, SessionStamp session, double enqueued) { Id = id; Command = command; Session = session; Enqueued = enqueued; }
    }
    public sealed class ApiReply
    {
        public readonly int Code;
        public readonly string Json;
        public readonly string Allow;
        public ApiReply(int code, string json, string allow = null) { Code = code; Json = json; Allow = allow; }
        public static ApiReply Error(int code, string reason) => new ApiReply(code, JsonCodec.Error(reason));
    }
}
