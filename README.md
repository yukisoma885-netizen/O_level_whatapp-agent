# Ralph GCE Agent

Autonomous WhatsApp AI agent for Cameroon GCE (Ordinary & Advanced Level) students. Built for community growth and educational support without spam.

## Features

- **Prospection**: Finds GCE candidates in WhatsApp groups, initiates contact with a 2-step approach (question → invite link only if interested)
- **Community Animation**: Keeps the educational group active with revision questions, encouragement, and helpful responses
- **Pamphlet Sales**: Naturally mentions GCE pamphlets/past papers when students ask for revision materials
- **Anti-Duplicate Memory**: Google Sheets database tracks every contact with status (`ignored_admin`, `contacted_step1`, `replied`, `link_sent`, `declined`, `joined`)
- **Anti-Ban Protection**: Human-like delays (45-120s between contacts), admin filtering, daily limits, message variations
- **Dual LLM**: NVIDIA Nemotron (OpenRouter) primary, Gemini fallback

## Architecture

```
├── config.py              # Settings & environment management
├── prompts.py             # System prompts & message templates
├── database.py            # Google Sheets anti-duplicate memory
├── llm_client.py          # Unified LLM client (Nemotron + Gemini)
├── whatsapp_connector.py  # WhatsApp gateway interface
├── agent.py               # Core agent logic (prospection + animation)
├── main.py                # FastAPI webhook server + background tasks
├── requirements.txt       # Python dependencies
├── Dockerfile             # Container image
├── docker-compose.yml     # Deployment config
└── .env.example           # Environment template
```

## Quick Start

### 1. Prerequisites

- Python 3.11+
- WhatsApp gateway (Baileys, WhatsApp Web API, etc.) running separately
- Google Cloud service account with Sheets API enabled
- OpenRouter API key (for Nemotron) and/or Gemini API key

### 2. Setup

```bash
# Clone and enter
cd O_level_whatapp-agent

# Create virtual environment
python -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your credentials

# Add Google Sheets credentials
# Place service account JSON as credentials.json

# Run
python main.py
```

### 3. Docker Deployment

```bash
# Build and run
docker-compose up -d --build

# View logs
docker-compose logs -f
```

## Configuration

Key environment variables (see `.env.example`):

| Variable | Description |
|----------|-------------|
| `WHATSAPP_GATEWAY_URL` | Your WhatsApp gateway endpoint |
| `WHATSAPP_SESSION_NAME` | Session identifier |
| `GOOGLE_SHEETS_CREDENTIALS_PATH` | Path to service account JSON |
| `OPENROUTER_API_KEY` | For Nemotron (primary) |
| `GEMINI_API_KEY` | For Gemini (fallback) |
| `COMMUNITY_GROUP_ID` | Target community group ID |
| `COMMUNITY_INVITE_LINK` | Group invite link to share |
| `PROSPECTION_GROUP_IDS` | Comma-separated group IDs to prospect |
| `MAX_DAILY_CONTACTS` | Daily limit (default 50) |

## WhatsApp Gateway

The agent expects a gateway with these endpoints:

- `GET /session/status` - Connection status
- `POST /session/start` - Start session (returns QR)
- `GET /session/qr` - Get QR code
- `POST /messages/send` - Send message
- `GET /groups` - List groups
- `GET /groups/{id}/participants` - Get participants with admin status
- `POST /webhook` - Incoming messages (configure gateway to call your `/webhook`)

Compatible gateways: Baileys (with REST wrapper), WhatsApp Web API, GoWhatsApp, etc.

## Google Sheets Setup

1. Create Google Cloud project
2. Enable Sheets API & Drive API
3. Create service account, download JSON
4. Share the spreadsheet with the service account email
5. Place JSON as `credentials.json`

The agent auto-creates the spreadsheet `Ralph_GCE_Prospection_DB` with columns:
`phone_number`, `name`, `group_name`, `group_id`, `status`, `step`, `first_contact_date`, `last_contact_date`, `reply_date`, `language`, `notes`

## Anti-Ban Measures

- **Admin filtering**: Skips group admins automatically
- **Deduplication**: Never contacts same number twice
- **Human delays**: 45-120s between contacts, 2-5s before each message
- **Daily limits**: Configurable max contacts/day (default 50)
- **Message variations**: 4 different step-1 openings rotated
- **Dedicated number**: Uses separate WhatsApp session/phone

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Basic health check |
| `/health` | GET | Detailed health + stats |
| `/stats` | GET | Agent statistics |
| `/webhook` | POST | WhatsApp webhook receiver |
| `/prospection/trigger` | POST | Manual prospection cycle |
| `/animation/trigger` | POST | Manual community animation |

## Project Structure

```
O_level_whatapp-agent/
├── .env.example          # Environment template
├── .gitignore
├── config.py             # Configuration
├── database.py           # Google Sheets DB
├── llm_client.py         # LLM client (Nemotron/Gemini)
├── prompts.py            # System prompts & templates
├── whatsapp_connector.py # WhatsApp gateway client
├── agent.py              # Core agent logic
├── main.py               # FastAPI app + background tasks
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## License

MIT