/// Platform-dispatching SSE client.
///
/// The agent's `/events` endpoint is authenticated with an `Authorization`
/// header, which the browser's `EventSource` cannot set — so on web we read the
/// stream with `fetch` + `ReadableStream`, and on native devices (Android/iOS,
/// the real phone target) with `dart:io`'s `HttpClient`, which streams the SSE
/// body incrementally. Both paths share the same [SseParser].
library;

export 'sse_stub.dart'
    if (dart.library.io) 'sse_io.dart'
    if (dart.library.js_interop) 'sse_web.dart';
