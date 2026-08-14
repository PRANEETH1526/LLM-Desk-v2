import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:llm_desk/services/api_service.dart';
import 'package:llm_desk/services/database_helper.dart';
import 'settings_drawer.dart';

class ChatPage extends StatefulWidget {
  final String task;
  final List<Map<String, dynamic>> councilMembers;
  final Map<String, dynamic> chairman;

  const ChatPage({
    super.key,
    required this.task,
    required this.councilMembers,
    required this.chairman,
  });

  @override
  State<ChatPage> createState() => _ChatPageState();
}

class _ChatPageState extends State<ChatPage> {
  final TextEditingController _inputCtrl = TextEditingController();
  final ScrollController _scrollCtrl = ScrollController();
  final _storage = const FlutterSecureStorage();

  String? conversationId;
  List<Map<String, String>> messages = [];
  bool isRunning = false;

  @override
  void initState() {
    super.initState();
    _loadHistory();
    _initServerSession();
  }

  // 1. Load old messages from Database
  Future<void> _loadHistory() async {
    final data = await DatabaseHelper.instance.getHistory();
    setState(() {
      messages = data.map((e) => {
        "role": e['role'].toString(),
        "text": e['text'].toString()
      }).toList();
    });
    _scrollToBottom();
  }

  // 2. Initial connection attempt
  Future<void> _initServerSession() async {
    final id = await ApiService.createConversation();
    if (mounted && id != null) {
      setState(() => conversationId = id);
    }
  }

  // 3. Send Message Logic (FIXED)
  void sendMessage() async {
    final text = _inputCtrl.text.trim();
    if (text.isEmpty) return;

    // Dismiss keyboard
    FocusScope.of(context).unfocus();

    // --- RECONNECTION LOGIC START ---
    if (conversationId == null) {
      print("⚠️ No Conversation ID. Attempting to connect...");

      final newId = await ApiService.createConversation();

      if (newId != null) {
        setState(() => conversationId = newId);
        print("✅ Connected! ID: $conversationId");
      } else {
        print("❌ Failed to connect.");
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(
                content: Text("Cannot connect to server. Check Internet."),
                backgroundColor: Colors.red,
              )
          );
        }
        return; // Stop if connection fails
      }
    }
    // --- RECONNECTION LOGIC END ---

    _inputCtrl.clear();

    // Update UI immediately
    setState(() {
      isRunning = true;
      messages.add({"role": "user", "text": text});
    });

    // Save User message to DB
    await DatabaseHelper.instance.insertMessage("user", text);
    _scrollToBottom();

    // Prepare Agents
    List<AgentConfig> agentObjs = [];
    AgentConfig chairmanObj;

    if (widget.councilMembers.isNotEmpty) {
      agentObjs = widget.councilMembers.map((m) => AgentConfig(
          name: m['name'], apiKey: m['apiKey'], model: m['model'])).toList();

      chairmanObj = AgentConfig(
          name: widget.chairman['name'], apiKey: widget.chairman['apiKey'], model: widget.chairman['model']);
    } else {
      // Fallback: Load from Storage or defaults
      String cKey = await _storage.read(key: 'chairman_key') ?? "";
      String cName = await _storage.read(key: 'chairman_name') ?? "Chairman";

      chairmanObj = AgentConfig(name: cName, apiKey: cKey, model: "openai/gpt-4o-mini");

      // Dummy members for fallback
      agentObjs.add(AgentConfig(name: "Member 1", apiKey: cKey, model: "openai/gpt-4o-mini"));
      agentObjs.add(AgentConfig(name: "Member 2", apiKey: cKey, model: "openai/gpt-4o-mini"));
    }

    String fullResponse = "";

    // Start Streaming
    final stream = ApiService.streamMessage(
        conversationId: conversationId!,
        prompt: text,
        members: agentObjs,
        chairman: chairmanObj,
        task: widget.task
    );

    await for (final event in stream) {
      if (!mounted) break;

      if (event['type'] == 'chairman_chunk') {
        setState(() {
          // If the last message is AI, append to it. If not, create new bubble.
          if (messages.isNotEmpty && messages.last['role'] == 'system') {
            messages.last['text'] = (messages.last['text'] ?? "") + event['chunk'];
          } else {
            messages.add({"role": "system", "text": event['chunk']});
          }
          fullResponse += event['chunk'];
        });
        _scrollToBottom();
      } else if (event['type'] == 'error') {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(content: Text("Error: ${event['message']}"), backgroundColor: Colors.red)
          );
        }
      }
    }

    // Save AI Response to DB when finished
    if (fullResponse.isNotEmpty) {
      await DatabaseHelper.instance.insertMessage("system", fullResponse);
    }

    setState(() => isRunning = false);
  }

  void _scrollToBottom() {
    Future.delayed(const Duration(milliseconds: 100), () {
      if (_scrollCtrl.hasClients) {
        _scrollCtrl.animateTo(
          _scrollCtrl.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      appBar: AppBar(
        title: const Text("LLM Desk", style: TextStyle(color: Colors.white)),
        backgroundColor: Colors.black,
        iconTheme: const IconThemeData(color: Colors.white),
        actions: [
          Builder(
            builder: (context) => IconButton(
              icon: const Icon(Icons.settings),
              onPressed: () => Scaffold.of(context).openEndDrawer(),
            ),
          ),
        ],
      ),
      endDrawer: const SettingsDrawer(),
      body: Column(
        children: [
          Expanded(
            child: ListView.builder(
              controller: _scrollCtrl,
              padding: const EdgeInsets.all(16),
              itemCount: messages.length,
              itemBuilder: (context, index) {
                final msg = messages[index];
                final isUser = msg['role'] == 'user';

                return Align(
                  alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
                  child: Container(
                    margin: const EdgeInsets.only(bottom: 16),
                    padding: const EdgeInsets.all(16),
                    constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.8),
                    decoration: BoxDecoration(
                      color: isUser ? Colors.white : Colors.grey[900],
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: Colors.white30),
                    ),
                    child: Text(
                      msg['text']!,
                      style: TextStyle(
                        color: isUser ? Colors.black : Colors.white,
                        fontSize: 16,
                      ),
                    ),
                  ),
                );
              },
            ),
          ),

          // INPUT AREA
          Container(
            padding: const EdgeInsets.all(16),
            decoration: const BoxDecoration(
                color: Colors.black,
                border: Border(top: BorderSide(color: Colors.white24))
            ),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _inputCtrl,
                    style: const TextStyle(color: Colors.white),
                    cursorColor: Colors.white,
                    decoration: InputDecoration(
                      hintText: "Type here...",
                      hintStyle: const TextStyle(color: Colors.grey),
                      filled: true,
                      fillColor: Colors.grey[900],
                      border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(30),
                          borderSide: BorderSide.none
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                CircleAvatar(
                  backgroundColor: Colors.white,
                  child: IconButton(
                    icon: isRunning
                        ? const SizedBox(height: 15, width: 15, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.black))
                        : const Icon(Icons.arrow_upward, color: Colors.black),
                    onPressed: isRunning ? null : sendMessage,
                  ),
                )
              ],
            ),
          )
        ],
      ),
    );
  }
}