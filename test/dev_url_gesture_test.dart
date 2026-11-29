// Verifies the hidden developer gesture: 7 quick taps on the "Acc & connections"
// tab open the backend-URL editor (non-release builds only). Tests run in debug
// mode (kReleaseMode == false), so this exercises the enabled path.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:llm_desk/agent/agent_api.dart';
import 'package:llm_desk/agent/agent_app.dart';

/// Fully offline fake: every tab's initState load returns empty.
class TabFakeApi extends AgentApi {
  TabFakeApi() : super('http://127.0.0.1:8000');
  @override
  Future<List<CredentialInfo>> listCredentials() async => [];
  @override
  Future<List<ProviderConnectionInfo>> listConnectedProviders() async => [];
  @override
  Future<List<ChatThreadInfo>> listThreads() async => [];
  @override
  Future<List<SessionSummary>> listSessions() async => [];
}

void main() {
  testWidgets('7 taps on the Accounts tab open the backend-URL editor (dev)',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: MainShell(api: TabFakeApi(), onReconfigure: (_) async {}),
    ));
    await tester.pump();

    final accTab = find.text('Acc&\nconnections');
    expect(accTab, findsOneWidget);

    // Fewer than 7 taps: no dialog.
    for (var i = 0; i < 6; i++) {
      await tester.tap(accTab);
      await tester.pump();
    }
    expect(find.text('Save & reconnect'), findsNothing);

    // The 7th tap opens the editor.
    await tester.tap(accTab);
    await tester.pumpAndSettle();
    expect(find.text('Backend server'), findsOneWidget);
    expect(find.text('Save & reconnect'), findsOneWidget);
  });
}
