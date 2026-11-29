// Regression for the Chat-tab scroll bug: a new reply must NOT yank the view
// back to the bottom when the user has scrolled up to read earlier content.
// Auto-scroll only applies when the user was already near the bottom.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:llm_desk/agent/agent_api.dart';
import 'package:llm_desk/agent/agent_app.dart';

class ScrollFakeApi extends AgentApi {
  ScrollFakeApi() : super('http://fake');

  @override
  Future<List<ProviderConnectionInfo>> listConnectedProviders() async => [
        ProviderConnectionInfo.fromJson({
          'id': 'p1',
          'provider': 'openai',
          'name': 'OpenAI',
          'models': ['gpt-4o-mini'],
        })
      ];

  @override
  Future<({String content, String threadId})> chat(
    String message, {
    String? threadId,
    String? provider,
    String? model,
  }) async {
    // A reply tall enough to exceed the viewport.
    final long = List.generate(60, (i) => 'line $i of the reply').join('\n\n');
    return (content: long, threadId: 't1');
  }
}

void main() {
  testWidgets('a new reply does not yank a scrolled-up user back to the bottom',
      (tester) async {
    final api = ScrollFakeApi();
    await tester.pumpWidget(MaterialApp(home: ConversationPage(api: api)));
    await tester.pumpAndSettle();

    // First message → reply; auto-scrolls to the bottom (user was at bottom).
    await tester.enterText(find.byType(TextField).last, 'first');
    await tester.tap(find.byIcon(Icons.arrow_upward_rounded));
    await tester.pumpAndSettle();

    final controller = tester.widget<ListView>(find.byType(ListView)).controller!;
    expect(controller.offset, greaterThan(0),
        reason: 'should have auto-scrolled to the bottom initially');

    // User scrolls up to read the start of the reply.
    controller.jumpTo(0);
    await tester.pump();

    // A new reply arrives while the user is scrolled up.
    await tester.enterText(find.byType(TextField).last, 'second');
    await tester.tap(find.byIcon(Icons.arrow_upward_rounded));
    await tester.pumpAndSettle();

    // The guard must have kept the user where they were, not jumped to the end.
    expect(controller.offset, lessThan(50),
        reason: 'must not auto-scroll while the user has scrolled up');
  });
}
