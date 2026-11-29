import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'sse_common.dart';

/// Native SSE via dart:io HttpClient — the path a real Android/iOS build takes.
/// The response body streams in incrementally, so tokens and tool events surface
/// as they happen rather than all at the end.
Stream<SseEvent> openSse(String url, Map<String, String> headers) {
  final controller = StreamController<SseEvent>();
  final client = HttpClient();
  final parser = SseParser();
  var cancelled = false;

  Future<void> run() async {
    try {
      final req = await client.getUrl(Uri.parse(url));
      headers.forEach(req.headers.set);
      req.headers.set('Accept', 'text/event-stream');
      final resp = await req.close();
      if (resp.statusCode != 200) {
        final body = await resp.transform(utf8.decoder).join();
        if (!controller.isClosed) {
          controller.add(SseEvent('error',
              {'message': 'HTTP ${resp.statusCode}: ${body.trim()}'}, null));
        }
        return;
      }
      await for (final chunk in resp.transform(utf8.decoder)) {
        if (cancelled) return;
        for (final ev in parser.add(chunk)) {
          if (controller.isClosed) return;
          controller.add(ev);
          if (ev.event == 'done') return;
        }
      }
    } catch (e) {
      if (!cancelled && !controller.isClosed) {
        controller.add(SseEvent('error', {'message': e.toString()}, null));
      }
    } finally {
      client.close(force: true);
      if (!controller.isClosed) await controller.close();
    }
  }

  controller.onListen = run;
  // Listener went away (widget disposed, navigation): abort the request so the
  // agent stream isn't consumed with no consumer.
  controller.onCancel = () {
    cancelled = true;
    client.close(force: true);
  };
  return controller.stream;
}
