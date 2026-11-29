// Headless end-to-end exercise of the REAL mobile client code (lib/agent/*)
// against a live backend. Runs on the Dart VM, so it takes the same dart:io
// streaming path an Android/iOS build uses (lib/agent/sse_io.dart) — i.e. this
// is the phone's networking + SSE-parsing code, driven without the GUI.
//
//   dart run tool/agent_smoke.dart [baseUrl]
//
// This is a console tool: printing to stdout is its whole point.
// ignore_for_file: avoid_print
import 'dart:convert';
import 'dart:typed_data';

import 'package:llm_desk/agent/agent_api.dart';

/// A 1x1 PNG — the smallest thing that is genuinely an image, so the backend
/// takes the multimodal path and inlines it for the model.
final _onePixelPng = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
);

Future<void> main(List<String> args) async {
  final base = args.isNotEmpty ? args.first : 'http://127.0.0.1:8000';
  final api = AgentApi(base);
  final email = 'smoke_${DateTime.now().millisecondsSinceEpoch}@example.com';

  print('▶ backend: $base');
  print('▶ register $email');
  await api.register(email, 'password123');
  print('  token: ${api.token!.substring(0, 18)}…');

  print('▶ store BYOK credentials (LLM key + GitHub PAT)');
  await api.addCredential(
      kind: 'llm_provider', providerName: 'openai', secret: 'sk-demo-key-1234');
  await api.addCredential(
      kind: 'git_host', providerName: 'github', secret: 'ghp_demo_pat_5678');

  print('▶ create session (clone repo into sandbox)…');
  final sid = await api.createSession(
    repoFullName: 'demo/repo',
    branch: 'main',
    modelProvider: 'openai',
    modelName: 'gpt-4o-mini',
  );
  print('  session: $sid');

  // Exercises the real three-step upload the phone performs: create the
  // record, PUT the bytes to whichever target the backend hands back
  // (pre-signed object storage, or this backend's blob endpoint in local dev),
  // then complete. `complete` fails with 409 unless the object really landed in
  // storage, so reaching the end of this proves the bytes arrived.
  print('▶ upload attachments (image + text file)');
  final imageId = await api.uploadAttachment(
    filename: 'screenshot.png',
    bytes: _onePixelPng,
    mimeType: 'image/png',
  );
  print('  image: $imageId');
  final logId = await api.uploadAttachment(
    filename: 'trace.log',
    bytes: Uint8List.fromList(utf8.encode('Traceback: boom\n')),
  );
  print('  file:  $logId  (mime inferred from the filename)');

  final prompt =
      'Add a subtract function to app.py (${DateTime.now().millisecondsSinceEpoch})';
  print('▶ send message with both attachments: "$prompt"');
  await api.postMessage(sid, prompt, attachmentIds: [imageId, logId]);

  print('▶ streaming events (as they arrive):');
  final buffer = StringBuffer();
  await for (final ev in api.streamEvents(sid)) {
    switch (ev.event) {
      case 'message.start':
        print('   ├─ message.start');
      case 'token':
        final t = ev.data['text'] as String? ?? '';
        buffer.write(t);
        print('   ├─ token      "$t"');
      case 'tool.start':
        print('   ├─ tool.start ${ev.data['name']}(${ev.data['arguments']})');
      case 'tool.end':
        print('   ├─ tool.end   ${ev.data['name']} ok=${ev.data['ok']} · ${ev.data['display']}');
      case 'message.complete':
        print('   ├─ message.complete');
      case 'error':
        print('   ├─ error ${ev.data['message']}');
      case 'done':
        print('   └─ done');
    }
  }
  print('  assembled assistant text: "${buffer.toString()}"');

  print('▶ fetch pending diffs');
  final diffs = await api.pendingDiffs(sid);
  for (final d in diffs) {
    print('  📄 ${d.filePath}');
    print('     after: ${d.after?.trim().replaceAll("\n", " ⏎ ")}');
  }

  print('▶ approve (commit + push to the local bare repo)');
  final res = await api.approve(sid, 'Approved via smoke test');
  print('  committed=${res['committed']} sha=${(res['commit_sha'] as String?)?.substring(0, 7)} '
      'pushed=${res['pushed']} files=${res['files']}');

  print('\n✅ full flow OK: auth → BYOK → session → attachments → '
      'streamed tool events → diff → approve');
}
