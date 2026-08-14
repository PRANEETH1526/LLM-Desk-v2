// lib/pages/openrouter_key_page.dart
import 'package:flutter/material.dart';
import 'success_page.dart';

class OpenRouterKeyPage extends StatefulWidget {
  final int count;
  const OpenRouterKeyPage({super.key, required this.count});

  @override
  State<OpenRouterKeyPage> createState() => _OpenRouterKeyPageState();
}

class _OpenRouterKeyPageState extends State<OpenRouterKeyPage> {
  final _formKey = GlobalKey<FormState>();
  final TextEditingController keyCtrl = TextEditingController();

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
      appBar: AppBar(title: const Text("OpenRouter API Key")),
      body: Form(
        key: _formKey,
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            children: [
              TextFormField(
                controller: keyCtrl,
                style: const TextStyle(color: Colors.white),
                decoration: const InputDecoration(labelText: "OpenRouter Key"),
                validator: (v) => (v == null || v.isEmpty) ? "API key required" : null,
              ),
              const SizedBox(height: 30),
              ElevatedButton(
                onPressed: () {
                  if (!_formKey.currentState!.validate()) return;
                  
                  // Same key for everyone
                  final members = List.generate(widget.count, (i) {
                    return {
                      "name": "Member ${i + 1}",
                      "apiKey": keyCtrl.text.trim(),
                      "model": "openai/gpt-4o-mini", // Default
                    };
                  });

                  final chairman = {
                    "name": "Chairman",
                    "apiKey": keyCtrl.text.trim(),
                    "model": "openai/gpt-4o-mini",
                    "provider": "openrouter" // Important flag
                  };

                  Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => SuccessPage(councilMembers: members, chairman: chairman),
                    ),
                  );
                },
                child: const Text("Continue"),
              ),
            ],
          ),
        ),
      ),
    );
  }
}