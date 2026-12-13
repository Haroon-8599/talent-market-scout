export interface HealthResponse {
  status: "ok";
  app_name: string;
  version: string;
  environment: string;
  llm_model: string;
  llm_configured: boolean;
  adzuna_configured: boolean;
  supported_markets: string[];
  timestamp: string;
}
