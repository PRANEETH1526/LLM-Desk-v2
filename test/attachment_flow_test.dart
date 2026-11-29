// Proves the Code tab can actually attach a file: pick it, see it listed,
// remove it, and — on send — upload it and pass the resulting ids to the
// message. The backend has supported attachments all along; this is the surface
// users touch, so it is worth pinning.
//
// This drives the REAL ChatPage widget. Only two boundaries are faked: the
// platform picker (no plugin channels in a widget test) and AgentApi.

import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:llm_desk/agent/agent_api.dart';
import 'package:llm_desk/agent/agent_app.dart';
import 'package:llm_desk/agent/attachment_picker.dart';
import 'package:llm_desk/agent/sse_common.dart';

class _RecordingApi extends AgentApi {
  _RecordingApi() : super('http://fake');

  final List<String> uploads = [];
  List<String>? sentIds;
  bool failUploads = false;
  bool postCalled = false;

  @override
  Future<String> uploadAttachment({
    required String filename,
    required Uint8List bytes,
    String? mimeType,
  }) async {
    if (failUploads) throw AgentApiException('upload exploded');
    uploads.add('$filename|${bytes.lengthInBytes}|$mimeType');
    return 'att-${uploads.length}';
  }

  @override
  Future<String> postMessage(
    String sessionId,
    String content, {
    List<String> attachmentIds = const [],
  }) async {
    postCalled = true;
    sentIds = attachmentIds;
    return '/sessions/$sessionId/events';
  }

  @override
  Stream<SseEvent> streamEvents(String sessionId, {int? lastEventId}) {
    final c = StreamController<SseEvent>();
    scheduleMicrotask(() async {
      c.add(SseEvent('message.complete', {'content': 'Looked at it.'}, 1));
      c.add(SseEvent('done', {}, 2));
      await c.close();
    });
    return c.stream;
  }

  @override
  Future<List<DiffEntry>> pendingDiffs(String sessionId) async => [];
}

/// Stands in for the real image/file pickers.
class _FakePicker extends AttachmentPicker {
  _FakePicker(this.result);

  final List<PickedAttachment> result;
  Object? error;
  AttachmentSource? askedFor;
  List<PickedAttachment> lost = const [];
  int recoverCalls = 0;

  @override
  Future<List<PickedAttachment>> pick(AttachmentSource source) async {
    askedFor = source;
    if (error != null) throw error!;
    return result;
  }

  @override
  Future<List<PickedAttachment>> recoverLost() async {
    recoverCalls++;
    return lost;
  }
}

PickedAttachment _file(String name, {int size = 12, String mime = 'image/png'}) {
  return PickedAttachment(
    filename: name,
    bytes: Uint8List.fromList(List.filled(size, 7)),
    mimeType: mime,
  );
}

Future<void> _pumpPage(WidgetTester tester, AgentApi api) async {
  await tester.pumpWidget(
    MaterialApp(home: ChatPage(api: api, sessionId: 'sess-1234abcd')),
  );
}

Future<void> _attach(WidgetTester tester, String optionLabel) async {
  await tester.tap(find.byIcon(Icons.add_photo_alternate_outlined));
  await tester.pumpAndSettle();
  await tester.tap(find.text(optionLabel));
  await tester.pumpAndSettle();
}

void main() {
  late AttachmentPicker original;

  setUp(() => original = AttachmentPicker.instance);
  tearDown(() => AttachmentPicker.instance = original);

  testWidgets('picked files are listed, then uploaded and sent with the message',
      (tester) async {
    final picker = _FakePicker([
      _file('screenshot.png', size: 32),
      _file('trace.log', size: 64, mime: 'text/plain'),
    ]);
    AttachmentPicker.instance = picker;
    final api = _RecordingApi();
    await _pumpPage(tester, api);

    await _attach(tester, 'Photo library');
    expect(picker.askedFor, AttachmentSource.gallery);

    // Both appear in the composer, with their sizes, before anything is sent.
    expect(find.textContaining('screenshot.png'), findsOneWidget);
    expect(find.textContaining('trace.log'), findsOneWidget);
    expect(api.uploads, isEmpty, reason: 'upload waits until send');

    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();

    // Uploaded in order, with the bytes and mime type the picker reported.
    expect(api.uploads, [
      'screenshot.png|32|image/png',
      'trace.log|64|text/plain',
    ]);
    // ...and the message carried the ids those uploads returned.
    expect(api.sentIds, ['att-1', 'att-2']);
    // The chips are cleared once sent, and the names show in the transcript.
    expect(find.textContaining('screenshot.png · '), findsNothing);
    expect(find.textContaining('📎 screenshot.png, trace.log'), findsOneWidget);
  });

  testWidgets('an attachment can be removed before sending', (tester) async {
    AttachmentPicker.instance = _FakePicker([_file('a.png'), _file('b.png')]);
    final api = _RecordingApi();
    await _pumpPage(tester, api);

    await _attach(tester, 'Photo library');
    expect(find.byType(Chip), findsNWidgets(2));

    await tester.tap(find.byIcon(Icons.close_rounded).first);
    await tester.pumpAndSettle();
    expect(find.byType(Chip), findsNWidgets(1));

    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(api.uploads, ['b.png|12|image/png']);
    expect(api.sentIds, ['att-1']);
  });

  testWidgets('sending without attachments passes no ids', (tester) async {
    AttachmentPicker.instance = _FakePicker(const []);
    final api = _RecordingApi();
    await _pumpPage(tester, api);

    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();

    expect(api.uploads, isEmpty);
    expect(api.sentIds, isEmpty);
  });

  testWidgets('a picker error is shown and nothing is attached', (tester) async {
    final picker = _FakePicker(const []);
    picker.error = AttachmentPickerException(
        'Photo access is off for this app. Enable it in Settings to attach images.');
    AttachmentPicker.instance = picker;
    final api = _RecordingApi();
    await _pumpPage(tester, api);

    await _attach(tester, 'Take a photo');
    expect(picker.askedFor, AttachmentSource.camera);
    expect(find.textContaining('Photo access is off'), findsOneWidget);
    expect(find.byType(Chip), findsNothing);
  });

  testWidgets('a failed upload surfaces and does not post the message',
      (tester) async {
    // Otherwise the agent would answer as if the file had never been attached.
    AttachmentPicker.instance = _FakePicker([_file('screenshot.png')]);
    final api = _RecordingApi()..failUploads = true;
    await _pumpPage(tester, api);

    await _attach(tester, 'File');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();

    expect(api.postCalled, isFalse);
    expect(find.textContaining('upload exploded'), findsOneWidget);
  });

  testWidgets('a pick Android lost on restart is recovered on open',
      (tester) async {
    // image_picker surfaces these only via retrieveLostData, after relaunch.
    final picker = _FakePicker(const [])..lost = [_file('from_camera.jpg')];
    AttachmentPicker.instance = picker;
    final api = _RecordingApi();
    await _pumpPage(tester, api);
    await tester.pumpAndSettle();

    expect(picker.recoverCalls, greaterThanOrEqualTo(1));
    expect(find.textContaining('from_camera.jpg'), findsOneWidget);
    expect(find.textContaining('recovered 1 attachment'), findsOneWidget);

    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(api.sentIds, ['att-1']);
  });

  testWidgets('a file over the size cap is refused with its name', (tester) async {
    AttachmentPicker.instance = _FakePicker([
      _file('huge.bin', size: AgentApi.maxAttachmentBytes + 1),
      _file('ok.png', size: 10),
    ]);
    final api = _RecordingApi();
    await _pumpPage(tester, api);

    await _attach(tester, 'File');

    expect(find.textContaining('huge.bin'), findsOneWidget);
    expect(find.textContaining('25MB limit'), findsOneWidget);
    // The acceptable one is still attached.
    expect(find.byType(Chip), findsNWidgets(1));
    expect(find.textContaining('ok.png'), findsOneWidget);

    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(api.uploads, ['ok.png|10|image/png']);
  });
}
