// Proves the ChatPage UI actually renders the backend's streamed events on
// screen: the streamed assistant token, the tool.start / tool.end tool-call
// events, and the proposed-diff card with a working Approve action.
//
// This drives the REAL ChatPage widget (lib/agent/agent_app.dart). Only the
// network boundary (AgentApi) is faked, feeding it the exact event shapes the
// live backend emits (verified separately by tool/agent_smoke.dart).
import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:llm_desk/agent/agent_api.dart';
import 'package:llm_desk/agent/agent_app.dart';
import 'package:llm_desk/agent/sse_common.dart';

/// Fake network boundary that replays the backend's real event sequence.
class FakeAgentApi extends AgentApi {
  final _controller = StreamController<SseEvent>();
  FakeAgentApi() : super('http://fake');

  /// Attachment ids the UI sent with the message, in order.
  List<String> sentAttachmentIds = const [];
  final List<String> uploaded = [];

  @override
  Future<String> uploadAttachment({
    required String filename,
    required Uint8List bytes,
    String? mimeType,
  }) async {
    uploaded.add('$filename:${bytes.lengthInBytes}:$mimeType');
    return 'att-${uploaded.length}';
  }

  @override
  Future<String> postMessage(
    String sessionId,
    String content, {
    List<String> attachmentIds = const [],
  }) async {
    sentAttachmentIds = attachmentIds;
    // Emit the same sequence the mock backend produces, asynchronously, so the
    // UI updates frame-by-frame like a real stream.
    scheduleMicrotask(() async {
      _controller.add(SseEvent('message.start', {'session_id': sessionId}, 1));
      await Future<void>.delayed(const Duration(milliseconds: 10));
      _controller.add(SseEvent(
          'tool.start',
          {
            'id': 'mock-1',
            'name': 'write_file',
            'arguments': {'path': 'agent_demo.txt', 'content': 'Agent handled…'}
          },
          2));
      await Future<void>.delayed(const Duration(milliseconds: 10));
      _controller.add(SseEvent(
          'tool.end',
          {
            'id': 'mock-1',
            'name': 'write_file',
            'ok': true,
            'display': 'wrote agent_demo.txt (57 chars)'
          },
          3));
      await Future<void>.delayed(const Duration(milliseconds: 10));
      _controller.add(SseEvent(
          'token', {'text': 'Done. I wrote your request to agent_demo.txt.'}, 4));
      _controller.add(SseEvent('message.complete',
          {'content': 'Done. I wrote your request to agent_demo.txt.'}, 5));
      _controller.add(SseEvent('done', {}, 6));
      await _controller.close();
    });
    return '/sessions/$sessionId/events';
  }

  @override
  Stream<SseEvent> streamEvents(String sessionId, {int? lastEventId}) =>
      _controller.stream;

  @override
  Future<List<DiffEntry>> pendingDiffs(String sessionId) async => [
        DiffEntry.fromJson({
          'id': 'd1',
          'file_path': 'agent_demo.txt',
          'before': null,
          'after': 'Agent handled request:\nAdd a subtract function to app.py\n',
          'applied': false,
        })
      ];

  bool approved = false;
  @override
  Future<Map<String, dynamic>> approve(String sessionId, String message,
      {bool push = true}) async {
    approved = true;
    return {
      'committed': true,
      'commit_sha': '2b5dc8aa1234',
      'pushed': true,
      'files': ['agent_demo.txt'],
    };
  }
}

void main() {
  testWidgets('streamed tokens, tool events, and diff approval render on screen',
      (tester) async {
    final api = FakeAgentApi();
    await tester.pumpWidget(
        MaterialApp(home: ChatPage(api: api, sessionId: 'sess-1234abcd')));

    // Send the prefilled message.
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();

    // The user's message bubble.
    expect(find.text('Add a subtract function to app.py'), findsOneWidget);

    // The tool-call events surfaced as they happened (not just final text).
    expect(find.textContaining('🔧 write_file'), findsOneWidget);
    expect(find.textContaining('wrote agent_demo.txt (57 chars)'), findsOneWidget);

    // The streamed assistant token rendered (now via GptMarkdown → RichText).
    expect(find.textContaining('Done. I wrote your request', findRichText: true),
        findsWidgets);

    // The proposed diff card appeared with the file + Approve/Reject.
    expect(find.text('Proposed changes'), findsOneWidget);
    expect(find.textContaining('agent_demo.txt'), findsWidgets);
    expect(find.text('Approve & commit'), findsOneWidget);
    expect(find.text('Reject'), findsOneWidget);

    // Approve commits and shows the commit result.
    await tester.tap(find.text('Approve & commit'));
    await tester.pumpAndSettle();
    expect(api.approved, isTrue);
    expect(find.textContaining('committed 2b5dc8a'), findsOneWidget);
  });
}
