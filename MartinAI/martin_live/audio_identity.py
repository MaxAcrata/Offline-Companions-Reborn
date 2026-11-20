"""Pure identity checks for opened audio streams. No PortAudio imports."""


def valid_identity(value):
    return (
        isinstance(value, dict)
        and set(value) == {"name", "hostapi", "channels"}
        and isinstance(value["name"], str)
        and 1 <= len(value["name"]) <= 512
        and isinstance(value["hostapi"], str)
        and 1 <= len(value["hostapi"]) <= 128
        and type(value["channels"]) is int
        and 1 <= value["channels"] <= 256
    )


def same_identity(first, second):
    if not valid_identity(first) or not valid_identity(second):
        return False

    def normalize(text):
        return " ".join(text.casefold().split())

    return first["channels"] == second["channels"] and all(
        normalize(first[k]) == normalize(second[k]) for k in ("name", "hostapi")
    )


def observed(index, query_device, query_hostapi, *, input_device=False):
    if type(index) is not int or index < 0:
        raise ValueError("audio_identity_unavailable")
    device = query_device(index)
    identity = {
        "name": device["name"],
        "hostapi": query_hostapi(device["hostapi"])["name"],
        "channels": int(
            device["max_input_channels" if input_device else "max_output_channels"]
        ),
    }
    if not valid_identity(identity):
        raise ValueError("audio_identity_unavailable")
    return identity


def opened_microphone(recorder, query_device, query_hostapi):
    native = recorder._stream._stream
    return observed(native.device, query_device, query_hostapi, input_device=True)


class ObservedStream:
    """Report actual stream start/close; no device opens or synchronization here."""

    def __init__(self, stream, cancelled, on_started, on_closed):
        self.stream, self.cancelled = stream, cancelled
        self.on_started, self.on_closed = on_started, on_closed
        self.failed = False
        self.closed = False

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def _call(self, name, *args, **kwargs):
        try:
            return getattr(self.stream, name)(*args, **kwargs)
        except Exception:
            self.failed = True
            raise

    def start(self):
        result = self._call("start")
        if self.on_started is not None and not (
            self.cancelled and self.cancelled.is_set()
        ):
            self.on_started()
        return result

    def write(self, data):
        return self._call("write", data)

    def stop(self):
        return self._call("stop")

    def abort(self):
        return self._call("abort")

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self._call("close")
        finally:
            if self.on_closed is not None:
                status = (
                    "error"
                    if self.failed
                    else "canceled"
                    if self.cancelled and self.cancelled.is_set()
                    else "completed"
                )
                self.on_closed(status)


def verified_player(
    base,
    expected,
    query_device,
    query_hostapi,
    on_open,
    on_started=None,
    on_closed=None,
):
    if expected is not None and not valid_identity(expected):
        raise ValueError("invalid_output_selection")

    class VerifiedPlayer(base):
        def play_blocking(self, *args, cancelled=None, **kwargs):
            self._play_cancelled = cancelled
            try:
                return super().play_blocking(*args, cancelled=cancelled, **kwargs)
            finally:
                self._play_cancelled = None

        def _open_stream(self, samplerate, channels):
            if expected is not None and not same_identity(
                expected, observed(self._device, query_device, query_hostapi)
            ):
                raise ValueError("output_device_changed")
            stream = super()._open_stream(samplerate, channels)
            try:
                actual = observed(stream.device, query_device, query_hostapi)
                if expected is not None and not same_identity(expected, actual):
                    raise ValueError("output_device_changed")
                on_open(actual)
                return ObservedStream(
                    stream,
                    getattr(self, "_play_cancelled", None),
                    on_started,
                    on_closed,
                )
            except Exception:
                stream.close()
                raise

    return VerifiedPlayer
