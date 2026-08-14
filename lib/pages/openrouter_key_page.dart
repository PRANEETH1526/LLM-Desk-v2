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
      appBar: AppBar(title: const Text("OpenRouter API Key")),

      body: Form(
        key: _formKey,
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            children: [
              TextFormField(
                controller: keyCtrl,
                decoration: const InputDecoration(labelText: "OpenRouter Key"),
                validator: (v) {
                  if (v == null || v.isEmpty) return "API key required";
                  return null;
                },
              ),
              const SizedBox(height: 30),

              ElevatedButton(
                onPressed: () {
                  if (!_formKey.currentState!.validate()) return;

                  // Generate members using same key
                  final members = List.generate(widget.count, (i) {
                    return {
                      "name": "Member ${i + 1}",
                      "apiKey": keyCtrl.text.trim(),
                      "model": "openai/gpt-4o-mini",
                    };
                  });

                  final chairman = {
                    "name": "Chairman",
                    "apiKey": keyCtrl.text.trim(),
                    "model": "openai/gpt-4o-mini",
                  };

                  Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) =>
                          SuccessPage(councilMembers: members, chairman: chairman),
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
