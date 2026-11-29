// Proves the Code-tab agent stream survives a dropped connection: when the SSE
// stream ends before the terminal 'done', ChatPage reconnects with the correct
// Last-Event-ID, the backend replay resumes, and the reply completes without
// duplication.

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:llm_desk/agent/agent_api.dart';
import 'package:llm_desk/agent/agent_app.dart';
import 'package:llm_desk/agent/sse_common.dart';

/// First connection drops mid-stream (no 'done'); the second continues from the
/// last seq, exactly as the real backend replays from Last-Event-ID.
class ReconnectFakeApi extends AgentApi {
  int calls = 0;
  int? lastIdOnReconnect;
  ReconnectFakeApi() : super('http://fake');

  @override
  Future<String> postMessage(
    String sessionId,
    String content, {
    List<String> attachmentIds = const [],
  }) async =>
      '/sessions/$sessionId/events';

  @override
  Stream<SseEvent> streamEvents(String sessionId, {int? lastEventId}) {
    calls++;
    if (calls > 1) lastIdOnReconnect = lastEventId;
    final c = StreamController<SseEvent>();
    scheduleMicrotask(() async {
      if (calls == 1) {
        c.add(SseEvent('message.start', {'session_id': sessionId}, 1));
        c.add(SseEvent('token', {'text': 'Hel'}, 2));
        await c.close(); // drop: stream ends without a 'done' event
      } else {
        // Reconnect: backend replays events after seq 2, then finishes.
        c.add(SseEvent('token', {'text': 'lo'}, 3));
        c.add(SseEvent('message.complete', {'content': 'Hello'}, 4));
        c.add(SseEvent('done', {}, 5));
        await c.close();
      }
    });
    return c.stream;
  }

  @override
  Future<List<DiffEntry>> pendingDiffs(String sessionId) async => [];
}

void main() {
  testWidgets('reconnects with Last-Event-ID and resumes after a drop',
      (tester) async {
    final api = ReconnectFakeApi();
    await tester.pumpWidget(
        MaterialApp(home: ChatPage(api: api, sessionId: 'sess-1234abcd')));

    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();

    // It reconnected exactly once, resuming from the last event it had seen.
    expect(api.calls, 2);
    expect(api.lastIdOnReconnect, 2);

    // The user saw a reconnecting notice and the assembled reply, once.
    expect(find.textContaining('reconnecting'), findsOneWidget);
    // Assistant text is rendered via GptMarkdown (RichText).
    expect(find.textContaining('Hello', findRichText: true), findsOneWidget);
  });
}
