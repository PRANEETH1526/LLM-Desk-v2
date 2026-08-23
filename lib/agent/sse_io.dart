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

  Future<void> run() async {
    try {
      final req = await client.getUrl(Uri.parse(url));
      headers.forEach(req.headers.set);
      req.headers.set('Accept', 'text/event-stream');
      final resp = await req.close();
      if (resp.statusCode != 200) {
        final body = await resp.transform(utf8.decoder).join();
        controller.add(SseEvent('error',
            {'message': 'HTTP ${resp.statusCode}: ${body.trim()}'}, null));
        await controller.close();
        client.close(force: true);
        return;
      }
      await for (final chunk in resp.transform(utf8.decoder)) {
        for (final ev in parser.add(chunk)) {
          controller.add(ev);
          if (ev.event == 'done') {
            await controller.close();
            client.close(force: true);
            return;
          }
        }
      }
      await controller.close();
    } catch (e) {
      controller.add(SseEvent('error', {'message': e.toString()}, null));
      await controller.close();
    } finally {
      client.close(force: true);
    }
  }

  controller.onListen = run;
  return controller.stream;
}
