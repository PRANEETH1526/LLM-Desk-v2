/// Shared Server-Sent Events (SSE) types + incremental parser used by both the
/// native (dart:io) and web (fetch/ReadableStream) stream clients.
library;

import 'dart:convert';

/// One SSE frame: an `event:` name plus its decoded JSON `data:` payload.
class SseEvent {
  final String event;
  final Map<String, dynamic> data;
  final int? id;
  const SseEvent(this.event, this.data, this.id);
}

/// Feed raw text chunks in; get whole SSE frames out. SSE frames are separated
/// by a blank line; within a frame we care about `id:`, `event:` and `data:`.
class SseParser {
  final _buf = StringBuffer();
  String _event = 'message';
  final List<String> _data = [];
  int? _id;

  /// Parse [chunk] and return any complete events it produced.
  List<SseEvent> add(String chunk) {
    final out = <SseEvent>[];
    _buf.write(chunk);
    final text = _buf.toString();
    // Split on line boundaries but keep an incomplete trailing line buffered.
    final lines = text.split(RegExp(r'\r\n|\r|\n'));
    // The last element is a (possibly empty) partial line — re-buffer it.
    _buf
      ..clear()
      ..write(lines.removeLast());
    for (final line in lines) {
      if (line.isEmpty) {
        final ev = _flush();
        if (ev != null) out.add(ev);
        continue;
      }
      if (line.startsWith(':')) continue; // comment / keepalive
      final idx = line.indexOf(':');
      final field = idx == -1 ? line : line.substring(0, idx);
      var value = idx == -1 ? '' : line.substring(idx + 1);
      if (value.startsWith(' ')) value = value.substring(1);
      switch (field) {
        case 'event':
          _event = value;
        case 'data':
          _data.add(value);
        case 'id':
          _id = int.tryParse(value);
      }
    }
    return out;
  }

  SseEvent? _flush() {
    if (_data.isEmpty) {
      _event = 'message';
      _id = null;
      return null;
    }
    final raw = _data.join('\n');
    Map<String, dynamic> parsed;
    try {
      final decoded = raw.isEmpty ? <String, dynamic>{} : jsonDecode(raw);
      parsed = decoded is Map<String, dynamic> ? decoded : {'value': decoded};
    } catch (_) {
      parsed = {'raw': raw};
    }
    final ev = SseEvent(_event, parsed, _id);
    _event = 'message';
    _data.clear();
    _id = null;
    return ev;
  }
}
