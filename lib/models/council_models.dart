class AgentConfig {
  String name;
  String apiKey;
  String model;

  AgentConfig({
    required this.name,
    required this.apiKey,
    required this.model
  });

  // This converts the object to JSON for the server
  Map<String, dynamic> toJson() => {
    'name': name,
    'api_key': apiKey,
    'model': model,
  };
}