-- Disposable credentials and isolated LangGraph checkpoints for the Agent API test.
\getenv agent_password AGENT_DB_PASSWORD
CREATE ROLE agent_state LOGIN PASSWORD :'agent_password';
CREATE DATABASE agent OWNER agent_state;
\getenv litellm_password LITELLM_DB_PASSWORD
CREATE ROLE litellm LOGIN PASSWORD :'litellm_password';
CREATE DATABASE litellm OWNER litellm;
