import 'sse_common.dart';

/// Fallback used only if neither dart:io nor js_interop is available.
Stream<SseEvent> openSse(String url, Map<String, String> headers) {
  throw UnsupportedError('SSE streaming not supported on this platform');
}
