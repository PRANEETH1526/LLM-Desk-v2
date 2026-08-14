// lib/pages/choose_api_mode_page.dart
import 'package:flutter/material.dart';
import 'enter_keys_page.dart';
import 'openrouter_key_page.dart';

class ChooseApiModePage extends StatelessWidget {
  final int count;

  const ChooseApiModePage({super.key, required this.count});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
      appBar: AppBar(title: const Text("Choose API Mode")),
      body: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          children: [
            const Text(
              "Select how you want to provide API keys:",
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w600, color: Colors.white),
            ),
            const SizedBox(height: 30),

            // OpenRouter mode
            ElevatedButton(
              onPressed: () {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => OpenRouterKeyPage(count: count),
                  ),
                );
              },
              child: const Text("Use OpenRouter API Key (Single Key)"),
            ),

            const SizedBox(height: 20),

            // Manual mode
            ElevatedButton(
              onPressed: () {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => EnterKeysPage(count: count),
                  ),
                );
              },
              child: const Text("Enter All API Keys Manually"),
            ),
          ],
        ),
      ),
    );
  }
}