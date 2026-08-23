/// Thin client for THIS repo's coding-agent backend (`backend/`).
///
/// Distinct from the legacy council client in `lib/services/api_service.dart`,
/// which targets a different product/endpoint set. This one speaks the real
/// backend protocol: JWT auth, BYOK credentials, sessions, streamed messages,
/// and approval-gated diffs.
library;

import 'dart:convert';

import 'package:http/http.dart' as http;

import 'sse_client.dart';
import 'sse_common.dart';

class AgentApiException implements Exception {
  final int? status;
  final String message;
  AgentApiException(this.message, {this.status});
  @override
  String toString() => message;
}

/// A proposed file change awaiting approval.
class DiffEntry {
  final String id;
  final String filePath;
  final String? before;
  final String? after;
  final bool applied;
  DiffEntry.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        filePath = j['file_path'] as String,
        before = j['before'] as String?,
        after = j['after'] as String?,
        applied = j['applied'] as bool? ?? false;
}

class AgentApi {
  String baseUrl;
  String? token;

  AgentApi(this.baseUrl);

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        if (token != null) 'Authorization': 'Bearer $token',
      };

  Uri _u(String path) => Uri.parse('$baseUrl$path');

  Map<String, dynamic> _decode(http.Response r) {
    dynamic body;
    try {
      body = r.body.isEmpty ? {} : jsonDecode(r.body);
    } catch (_) {
      body = {'detail': r.body};
    }
    if (r.statusCode >= 400) {
      final detail = body is Map ? body['detail'] : body;
      throw AgentApiException('${detail ?? 'Request failed'}',
          status: r.statusCode);
    }
    return body is Map<String, dynamic> ? body : {'value': body};
  }

  // --- Auth ---
  Future<void> register(String email, String password) async {
    final r = await http.post(_u('/auth/register'),
        headers: _headers,
        body: jsonEncode({'email': email, 'password': password}));
    token = _decode(r)['access_token'] as String;
  }

  Future<void> login(String email, String password) async {
    final r = await http.post(_u('/auth/login'),
        headers: _headers,
        body: jsonEncode({'email': email, 'password': password}));
    token = _decode(r)['access_token'] as String;
  }

  // --- BYOK credentials ---
  Future<void> addCredential({
    required String kind, // 'llm_provider' | 'git_host'
    required String providerName, // 'openai' | 'anthropic' | 'github'
    required String secret,
    String label = 'default',
  }) async {
    final r = await http.post(_u('/credentials'),
        headers: _headers,
        body: jsonEncode({
          'kind': kind,
          'provider_name': providerName,
          'secret': secret,
          'label': label,
        }));
    _decode(r);
  }

  // --- Sessions ---
  Future<String> createSession({
    required String repoFullName,
    required String branch,
    required String modelProvider,
    required String modelName,
  }) async {
    final r = await http.post(_u('/sessions'),
        headers: _headers,
        body: jsonEncode({
          'repo_full_name': repoFullName,
          'branch': branch,
          'model_provider': modelProvider,
          'model_name': modelName,
        }));
    return _decode(r)['id'] as String;
  }

  // --- Messages ---
  /// Posts a user message; the agent runs in the background. Returns the URL to
  /// open for the SSE event stream.
  Future<String> postMessage(String sessionId, String content) async {
    final r = await http.post(_u('/sessions/$sessionId/messages'),
        headers: _headers, body: jsonEncode({'content': content}));
    return _decode(r)['events_url'] as String;
  }

  /// Opens the live SSE event stream for a session.
  Stream<SseEvent> streamEvents(String sessionId) {
    final auth = <String, String>{
      if (token != null) 'Authorization': 'Bearer $token',
    };
    return openSse('$baseUrl/sessions/$sessionId/events', auth);
  }

  // --- Diffs + approval ---
  Future<List<DiffEntry>> pendingDiffs(String sessionId) async {
    final r = await http.get(_u('/sessions/$sessionId/diffs?applied=false'),
        headers: _headers);
    if (r.statusCode >= 400) _decode(r);
    final list = jsonDecode(r.body) as List;
    return list
        .map((e) => DiffEntry.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<Map<String, dynamic>> approve(String sessionId, String message,
      {bool push = true}) async {
    final r = await http.post(_u('/sessions/$sessionId/approve'),
        headers: _headers,
        body: jsonEncode({'message': message, 'push': push}));
    return _decode(r);
  }
}
