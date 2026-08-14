import 'dart:ui';
import 'package:flutter/material.dart';
import 'success_page.dart'; // Ensure this file exists
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

class EnterKeysPage extends StatefulWidget {
  final int count;
  const EnterKeysPage({super.key, required this.count});

  @override
  State<EnterKeysPage> createState() => _EnterKeysPageState();
}

class _EnterKeysPageState extends State<EnterKeysPage> {
  // 1. Initialize Storage
  final _storage = const FlutterSecureStorage();

  final _formKey = GlobalKey<FormState>();
  late List<TextEditingController> nameCtrls;
  late List<TextEditingController> keyCtrls;
  late List<String> selectedModels;

  final chairmanName = TextEditingController(text: "Chairman");
  final chairmanKey = TextEditingController();
  String chairmanModel = "openai/gpt-4o-mini";

  final List<String> modelOptions = [
    "openai/gpt-4o-mini",
    "google/gemini-2.5-flash",
    "meta-llama/llama-3.1-70b",
    "anthropic/claude-3-haiku",
  ];

  @override
  void initState() {
    super.initState();
    // Initialize controllers
    nameCtrls = List.generate(widget.count, (i) => TextEditingController(text: "Member ${i + 1}"));
    keyCtrls = List.generate(widget.count, (i) => TextEditingController());
    selectedModels = List.generate(widget.count, (i) => "openai/gpt-4o-mini");

    // 2. Load saved keys immediately
    _loadSavedKeys();
  }

  // 3. Logic to read from secure storage
  Future<void> _loadSavedKeys() async {
    // Load Chairman
    String? cKey = await _storage.read(key: 'chairman_key');
    String? cName = await _storage.read(key: 'chairman_name');

    if (cKey != null && mounted) setState(() => chairmanKey.text = cKey);
    if (cName != null && mounted) setState(() => chairmanName.text = cName);

    // Load Members
    for (int i = 0; i < widget.count; i++) {
      String? mKey = await _storage.read(key: 'member_${i}_key');
      String? mName = await _storage.read(key: 'member_${i}_name');

      if (mKey != null && mounted) {
        setState(() => keyCtrls[i].text = mKey);
      }
      if (mName != null && mounted) {
        setState(() => nameCtrls[i].text = mName);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      // Ensure your background image is in the parent or add backgroundColor here
      backgroundColor: Colors.grey[900],
      appBar: AppBar(
        title: const Text("Enter API Keys", style: TextStyle(color: Colors.white)),
        backgroundColor: Colors.transparent,
        iconTheme: const IconThemeData(color: Colors.white),
      ),
      body: Form(
        key: _formKey,
        child: ListView(
          padding: const EdgeInsets.all(18),
          children: [
            ...List.generate(widget.count, (i) {
              return Padding(
                padding: const EdgeInsets.only(bottom: 20),
                child: _glassPanel(
                  child: Column(
                    children: [
                      Text("Member ${i + 1}", style: const TextStyle(color: Colors.white70, fontWeight: FontWeight.bold)),
                      TextFormField(
                          controller: nameCtrls[i],
                          style: const TextStyle(color: Colors.white),
                          decoration: _input("Name")
                      ),
                      const SizedBox(height: 10),
                      TextFormField(
                          controller: keyCtrls[i],
                          obscureText: true,
                          style: const TextStyle(color: Colors.white),
                          decoration: _input("API Key")
                      ),
                      const SizedBox(height: 10),
                      _modelDropdown(selectedModels[i], (v) => setState(() => selectedModels[i] = v)),
                    ],
                  ),
                ),
              );
            }),

            _glassPanel(
              child: Column(
                children: [
                  const Text("Chairman", style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 16)),
                  TextFormField(
                      controller: chairmanName,
                      style: const TextStyle(color: Colors.white),
                      decoration: _input("Name")
                  ),
                  TextFormField(
                      controller: chairmanKey,
                      obscureText: true,
                      style: const TextStyle(color: Colors.white),
                      decoration: _input("API Key")
                  ),
                  const SizedBox(height: 10),
                  _modelDropdown(chairmanModel, (v) => setState(() => chairmanModel = v)),
                ],
              ),
            ),
            const SizedBox(height: 30),

            ElevatedButton(
              style: ElevatedButton.styleFrom(
                backgroundColor: Colors.blueAccent,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.all(16),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
              ),
              onPressed: () async { // Make this async
                if (_formKey.currentState!.validate()) {

                  // 4. Save Keys to Secure Storage
                  await _storage.write(key: 'chairman_key', value: chairmanKey.text);
                  await _storage.write(key: 'chairman_name', value: chairmanName.text);

                  for (int i = 0; i < widget.count; i++) {
                    await _storage.write(key: 'member_${i}_key', value: keyCtrls[i].text);
                    await _storage.write(key: 'member_${i}_name', value: nameCtrls[i].text);
                  }

                  // Prepare data for navigation
                  final members = List.generate(widget.count, (i) => {
                    "name": nameCtrls[i].text, "apiKey": keyCtrls[i].text, "model": selectedModels[i]
                  });
                  final chair = {
                    "name": chairmanName.text, "apiKey": chairmanKey.text, "model": chairmanModel, "provider": "manual"
                  };

                  if (context.mounted) {
                    Navigator.push(context, MaterialPageRoute(builder: (_) => SuccessPage(councilMembers: members, chairman: chair)));
                  }
                }
              },
              child: const Text("Submit", style: TextStyle(fontSize: 18)),
            ),
          ],
        ),
      ),
    );
  }

  InputDecoration _input(String label) => InputDecoration(
    labelText: label,
    labelStyle: const TextStyle(color: Colors.white70),
    enabledBorder: const UnderlineInputBorder(borderSide: BorderSide(color: Colors.white24)),
    focusedBorder: const UnderlineInputBorder(borderSide: BorderSide(color: Colors.blueAccent)),
  );

  Widget _modelDropdown(String value, Function(String) onChanged) {
    return SizedBox(
      width: double.infinity,
      child: DropdownButton<String>(
        value: value,
        dropdownColor: Colors.grey[900], // Dark background for dropdown
        isExpanded: true,
        underline: Container(height: 1, color: Colors.white24),
        icon: const Icon(Icons.arrow_drop_down, color: Colors.white70),
        items: modelOptions.map((m) => DropdownMenuItem(
            value: m,
            child: Text(m, style: const TextStyle(color: Colors.white))
        )).toList(),
        onChanged: (v) => onChanged(v!),
      ),
    );
  }

  Widget _glassPanel({required Widget child}) {
    return ClipRRect(
      borderRadius: BorderRadius.circular(24),
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 10, sigmaY: 10),
        child: Container(
          padding: const EdgeInsets.all(20),
          // Changed to withOpacity for broader compatibility
          decoration: BoxDecoration(color: Colors.white.withOpacity(0.12), borderRadius: BorderRadius.circular(24)),
          child: child,
        ),
      ),
    );
  }
}