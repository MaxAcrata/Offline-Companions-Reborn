using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

namespace MartinBridge.Http
{
    // Four fixed workers, no Task-per-client. One HTTP request per connection; no Unity references.
    public sealed class HttpTransport : IDisposable
    {
        private readonly object _sync = new object();
        private readonly HashSet<TcpClient> _clients = new HashSet<TcpClient>();
        private readonly HttpOptions _options;
        private readonly ApiRouter _router;
        private readonly Thread[] _workers = new Thread[4];
        private TcpListener _listener;
        private volatile bool _running;
        private bool _disposed;
        public HttpTransport(HttpOptions options, HttpCommandStore store, string version)
        { _options = options.Copy(); _router = new ApiRouter(_options, store, version); }
        public bool Start(out string diagnostic)
        {
            diagnostic = "http_disabled";
            if (!_options.Enabled) return false;
            if (!_options.Valid) { diagnostic = "http_invalid_configuration"; return false; }
            lock (_sync)
            {
                if (_disposed || _running) { diagnostic = "http_unavailable"; return false; }
                try
                {
                    _listener = new TcpListener(IPAddress.Loopback, _options.Port);
                    _listener.Start(8); _running = true;
                    for (int i = 0; i < _workers.Length; i++)
                    {
                        _workers[i] = new Thread(Worker) { IsBackground = true, Name = "MartinBridge HTTP " + i };
                        _workers[i].Start();
                    }
                    diagnostic = "http_ready"; return true;
                }
                catch (Exception)
                {
                    _running = false; _listener?.Stop(); diagnostic = "http_start_failed"; return false;
                }
            }
        }
        private void Worker()
        {
            while (_running)
            {
                TcpClient client = null;
                try
                {
                    client = _listener.AcceptTcpClient();
                    lock (_sync) { if (!_running) { client.Close(); return; } _clients.Add(client); }
                    if (!(client.Client.RemoteEndPoint is IPEndPoint remote) || !remote.Address.Equals(IPAddress.Loopback)) continue;
                    client.ReceiveTimeout = 1000; client.SendTimeout = 1000; client.NoDelay = true;
                    using (NetworkStream stream = client.GetStream())
                    {
                        ApiReply reply;
                        try { reply = ReadRequest(stream); }
                        catch (ProtocolError e) { reply = ApiReply.Error(e.Code, e.Reason); }
                        WriteReply(stream, reply);
                    }
                }
                catch (Exception e) when (e is IOException || e is SocketException || e is ObjectDisposedException || e is InvalidOperationException) { }
                catch (Exception) { /* Transport failures never escape into Unity or disclose request data. */ }
                finally
                {
                    if (client != null) { lock (_sync) _clients.Remove(client); client.Close(); }
                }
            }
        }
        private ApiReply ReadRequest(NetworkStream stream)
        {
            var timer = Stopwatch.StartNew(); var header = new List<byte>(1024);
            while (true)
            {
                if (timer.ElapsedMilliseconds > 2000) throw new ProtocolError(400, "read_timeout");
                int b = stream.ReadByte(); if (b < 0) throw new ProtocolError(400, "incomplete_request");
                if (b > 127 || b == 0) throw new ProtocolError(400, "invalid_headers");
                header.Add((byte)b);
                if (header.Count > 8192) throw new ProtocolError(400, "headers_too_large");
                int n = header.Count;
                if (n >= 4 && header[n - 4] == 13 && header[n - 3] == 10 && header[n - 2] == 13 && header[n - 1] == 10) break;
            }
            string[] lines = Encoding.ASCII.GetString(header.ToArray()).Split(new[] { "\r\n" }, StringSplitOptions.None);
            string[] request = lines[0].Split(' ');
            if (request.Length != 3 || request[2] != "HTTP/1.1" || request[0].Length > 16 || request[1].Length > 256 || !request[1].StartsWith("/", StringComparison.Ordinal))
                throw new ProtocolError(400, "invalid_request_line");
            var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 1; i < lines.Length - 2; i++)
            {
                int colon = lines[i].IndexOf(':');
                if (colon < 1 || headers.ContainsKey(lines[i].Substring(0, colon))) throw new ProtocolError(400, "invalid_headers");
                string key = lines[i].Substring(0, colon);
                foreach (char c in key) if (!(char.IsLetterOrDigit(c) || c == '-')) throw new ProtocolError(400, "invalid_headers");
                string value = lines[i].Substring(colon + 1).Trim(' ', '\t');
                foreach (char c in value) if (c < 32 || c == 127) throw new ProtocolError(400, "invalid_headers");
                headers.Add(key, value);
            }
            headers.TryGetValue("Authorization", out string authorization);
            if (!_options.Authorize(authorization)) return ApiReply.Error(401, "unauthorized");
            if (!headers.TryGetValue("Host", out string host) || host != "127.0.0.1:" + _options.Port.ToString(CultureInfo.InvariantCulture))
                throw new ProtocolError(400, "invalid_host");
            if (headers.ContainsKey("Transfer-Encoding") || headers.ContainsKey("Expect")) throw new ProtocolError(400, "unsupported_framing");
            int length = 0;
            if (headers.TryGetValue("Content-Length", out string raw))
            {
                if (!long.TryParse(raw, NumberStyles.None, CultureInfo.InvariantCulture, out long value)) throw new ProtocolError(400, "invalid_length");
                if (value > _options.BodyMaxBytes) throw new ProtocolError(413, "body_too_large");
                length = (int)value;
            }
            else if (request[0] == "POST") throw new ProtocolError(400, "length_required");
            var body = new byte[length]; int read = 0;
            while (read < length)
            {
                if (timer.ElapsedMilliseconds > 2000) throw new ProtocolError(400, "read_timeout");
                int count = stream.Read(body, read, length - read);
                if (count <= 0) throw new ProtocolError(400, "incomplete_body");
                read += count;
            }
            headers.TryGetValue("Content-Type", out string contentType);
            return _router.Route(request[0], request[1], authorization, contentType, body);
        }
        private static void WriteReply(NetworkStream stream, ApiReply reply)
        {
            byte[] body = Encoding.UTF8.GetBytes(reply.Json);
            string header = "HTTP/1.1 " + reply.Code.ToString(CultureInfo.InvariantCulture) + " " + StatusText(reply.Code)
                + "\r\nContent-Type: application/json; charset=utf-8\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: "
                + body.Length.ToString(CultureInfo.InvariantCulture) + "\r\n" + (reply.Allow == null ? "" : "Allow: " + reply.Allow + "\r\n") + "\r\n";
            byte[] bytes = Encoding.ASCII.GetBytes(header); stream.Write(bytes, 0, bytes.Length); stream.Write(body, 0, body.Length);
        }
        private static string StatusText(int code)
        {
            switch (code) { case 200: return "OK"; case 202: return "Accepted"; case 400: return "Bad Request"; case 401: return "Unauthorized";
                case 404: return "Not Found"; case 405: return "Method Not Allowed"; case 409: return "Conflict"; case 413: return "Payload Too Large";
                case 415: return "Unsupported Media Type"; default: return "Service Unavailable"; }
        }
        public void Dispose()
        {
            lock (_sync)
            {
                if (_disposed) return;
                _disposed = true; _running = false; _listener?.Stop();
                foreach (TcpClient client in _clients) client.Close();
            }
            var budget = Stopwatch.StartNew();
            foreach (Thread worker in _workers)
                if (worker != null && worker != Thread.CurrentThread) worker.Join(Math.Max(0, 500 - (int)budget.ElapsedMilliseconds));
        }
        private sealed class ProtocolError : Exception
        {
            public readonly int Code; public readonly string Reason;
            public ProtocolError(int code, string reason) { Code = code; Reason = reason; }
        }
    }
}
