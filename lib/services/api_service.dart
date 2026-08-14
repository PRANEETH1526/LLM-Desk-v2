import 'dart:convert';
import 'dart:async';
import 'package:http/http.dart' as http;


const String BASE_URL = "https://llm-desk-backend5242.vercel.app";

// --- MODEL CLASS ---
class AgentConfig {
  String name;
  String apiKey;
  String model;

  AgentConfig({
    required this.name,
    required this.apiKey,
    required this.model
  });

  Map<String, dynamic> toJson() => {
    'name': name,
    'api_key': apiKey,
    'model': model,
  };
}

class ApiService {

  // 1. Test Key
  static Future<Map<String, dynamic>> testKey(String key, String model) async {
    try {
      // 🔴 FIX 2: Added "/api" prefix to match backend
      final response = await http.post(
        Uri.parse('$BASE_URL/api/test_key'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'api_key': key, 'model': model}),
      );
      if (response.statusCode == 200) {
        return jsonDecode(response.body);
      } else {
        return {'ok': false, 'message': 'Server error ${response.statusCode}'};
      }
    } catch (e) {
      return {'ok': false, 'message': 'Connection failed: $e'};
    }
  }

  // 2. Create Conversation
  static Future<String?> createConversation() async {
    try {
      // 🔴 FIX 3: Added "/api" prefix to match backend: @app.post("/api/conversations")
      final url = Uri.parse('$BASE_URL/api/conversations');
      print("Connecting to: $url");

      final response = await http.post(
        url,
        headers: {
          "Content-Type": "application/json",
          "Accept": "application/json"
        },
        body: jsonEncode({}), // Empty JSON object
      );

      print("Response Status: ${response.statusCode}");

      if (response.statusCode == 200) {
        final data = jsonDecode(response.body);
        print("✅ Conversation Created: ${data['id']}");
        return data['id'];
      } else {
        print("❌ Server Error: ${response.body}");
      }
    } catch (e) {
      print("❌ Error creating conversation: $e");
    }
    return null;
  }

  // 3. Stream Message
  static Stream<Map<String, dynamic>> streamMessage({
    required String conversationId,
    required String prompt,
    required List<AgentConfig> members,
    required AgentConfig chairman,
    required String task,
  }) async* {

    final client = http.Client();

    // 🔴 FIX 4:
    // - Added "/api" prefix
    // - Removed extra "/chat" at the end
    // Backend: @app.post("/api/conversations/{conversation_id}/message/stream")
    final request = http.Request(
        'POST',
        Uri.parse('$BASE_URL/api/conversations/$conversationId/message/stream')
    );

    request.headers['Content-Type'] = 'application/json';
    request.headers['Accept'] = 'text/event-stream';

    request.body = jsonEncode({
      'content': prompt,
      'council': members.map((e) => e.toJson()).toList(),
      'chairman': chairman.toJson(),
      'task': task
    });

    try {
      final response = await client.send(request);

      if (response.statusCode != 200) {
        yield {'type': 'error', 'message': 'Server returned ${response.statusCode}'};
        return;
      }

      await for (final line in response.stream.transform(utf8.decoder).transform(const LineSplitter())) {
        if (line.startsWith('data: ')) {
          final jsonStr = line.substring(6);
          try {
            if (jsonStr.trim().isNotEmpty) {
              yield jsonDecode(jsonStr) as Map<String, dynamic>;
            }
          } catch (e) {
            print("Parse Error: $e");
          }
        }
      }
    } catch (e) {
      yield {'type': 'error', 'message': e.toString()};
    } finally {
      client.close();
    }
  }
}