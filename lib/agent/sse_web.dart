import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';

import 'package:web/web.dart' as web;

import 'sse_common.dart';

/// Web SSE via the Fetch API + ReadableStream. Unlike `EventSource`, `fetch`
/// lets us send the `Authorization` header the agent API requires, and reading
/// the response body's ReadableStream gives us the chunks incrementally, so the
/// UI updates as events arrive rather than all at the end.
Stream<SseEvent> openSse(String url, Map<String, String> headers) {
  final controller = StreamController<SseEvent>();
  final parser = SseParser();
  var cancelled = false;
  web.ReadableStreamDefaultReader? reader;

  Future<void> run() async {
    try {
      final h = web.Headers();
      headers.forEach((k, v) => h.set(k, v));
      h.set('Accept', 'text/event-stream');
      final resp = await web.window
          .fetch(url.toJS, web.RequestInit(method: 'GET', headers: h))
          .toDart;
      if (resp.status != 200) {
        final body = (await resp.text().toDart).toDart;
        if (!controller.isClosed) {
          controller.add(SseEvent('error',
              {'message': 'HTTP ${resp.status}: ${body.trim()}'}, null));
        }
        return;
      }
      final body = resp.body;
      if (body == null) return;
      reader = body.getReader() as web.ReadableStreamDefaultReader;
      while (true) {
        if (cancelled) return;
        final result = await reader!.read().toDart;
        if (result.done) break;
        final value = result.value;
        if (value != null) {
          final bytes = (value as JSUint8Array).toDart;
          final text = utf8.decode(bytes, allowMalformed: true);
          for (final ev in parser.add(text)) {
            if (controller.isClosed) return;
            controller.add(ev);
            if (ev.event == 'done') return;
          }
        }
      }
    } catch (e) {
      if (!cancelled && !controller.isClosed) {
        controller.add(SseEvent('error', {'message': e.toString()}, null));
      }
    } finally {
      if (!controller.isClosed) await controller.close();
    }
  }

  controller.onListen = run;
  // Listener went away (widget disposed, navigation): abort the fetch reader so
  // the agent stream isn't consumed with no consumer.
  controller.onCancel = () {
    cancelled = true;
    try {
      reader?.cancel();
    } catch (_) {
      // Reader may already be released; nothing to do.
    }
  };
  return controller.stream;
}
