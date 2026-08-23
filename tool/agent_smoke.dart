// Headless end-to-end exercise of the REAL mobile client code (lib/agent/*)
// against a live backend. Runs on the Dart VM, so it takes the same dart:io
// streaming path an Android/iOS build uses (lib/agent/sse_io.dart) — i.e. this
// is the phone's networking + SSE-parsing code, driven without the GUI.
//
//   dart run tool/agent_smoke.dart [baseUrl]
//
import 'package:llm_desk/agent/agent_api.dart';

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

  final prompt =
      'Add a subtract function to app.py (${DateTime.now().millisecondsSinceEpoch})';
  print('▶ send message: "$prompt"');
  await api.postMessage(sid, prompt);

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

  print('\n✅ full flow OK: auth → BYOK → session → streamed tool events → diff → approve');
}
