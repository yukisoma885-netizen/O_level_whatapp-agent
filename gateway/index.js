/**
 * WhatsApp Gateway for Ralph GCE Agent
 * Uses Baileys (WhatsApp Web API) to connect to WhatsApp
 * Provides REST API for the Python agent to send/receive messages
 */

require('dotenv').config();
const express = require('express');
const { default: makeWASocket, useMultiFileAuthState, DisconnectReason, fetchLatestBaileysVersion, makeCacheableSignalKeyStore } = require('@whiskeysockets/baileys');
const pino = require('pino');
const QRCode = require('qrcode-terminal');
const axios = require('axios');
const path = require('path');
const fs = require('fs');

const app = express();
app.use(express.json());

const PORT = process.env.GATEWAY_PORT || 3000;
const SESSION_NAME = process.env.WHATSAPP_SESSION_NAME || 'ralph_gce';
const AGENT_WEBHOOK_URL = process.env.AGENT_WEBHOOK_URL || 'http://ralph-gce-agent:8000/webhook';
const API_KEY = process.env.WHATSAPP_GATEWAY_API_KEY || '';

const logger = pino({ level: 'info' }, pino.destination(1));

let sock = null;
let isConnected = false;
let myNumber = null;
const messageQueue = [];

// Auth state path
const AUTH_DIR = path.join(__dirname, 'auth_info', SESSION_NAME);

// Ensure auth directory exists
if (!fs.existsSync(AUTH_DIR)) {
    fs.mkdirSync(AUTH_DIR, { recursive: true });
}

// Middleware for API key auth
const authMiddleware = (req, res, next) => {
    if (API_KEY) {
        const providedKey = req.headers['x-api-key'] || req.query.api_key;
        if (providedKey !== API_KEY) {
            return res.status(401).json({ error: 'Invalid API key' });
        }
    }
    next();
};

// ==================== BAILEYS SOCKET SETUP ====================

async function connectToWhatsApp() {
    const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
    const { version, isLatest } = await fetchLatestBaileysVersion();
    
    logger.info({ version, isLatest }, 'Baileys version');

    sock = makeWASocket({
        version,
        logger: logger.child({ level: 'silent' }),
        printQRInTerminal: false,
        auth: {
            creds: state.creds,
            keys: makeCacheableSignalKeyStore(state.keys, logger),
        },
        generateHighQualityLinkPreview: true,
        syncFullHistory: false,
        markOnlineOnConnect: true,
    });

    sock.ev.on('creds.update', saveCreds);

    sock.ev.on('connection.update', (update) => {
        const { connection, lastDisconnect, qr } = update;
        
        if (qr) {
            logger.info('QR Code received - scan with WhatsApp');
            QRCode.generate(qr, { small: true });
        }

        if (connection === 'open') {
            isConnected = true;
            myNumber = sock.user?.id?.split(':')[0] || null;
            logger.info({ myNumber }, 'WhatsApp connected');
            processMessageQueue();
        } else if (connection === 'close') {
            isConnected = false;
            const shouldReconnect = lastDisconnect?.error?.output?.statusCode !== DisconnectReason.loggedOut;
            logger.info({ shouldReconnect, error: lastDisconnect?.error }, 'Connection closed');
            
            if (shouldReconnect) {
                setTimeout(connectToWhatsApp, 5000);
            } else {
                logger.info('Logged out, need new QR scan');
            }
        }
    });

    sock.ev.on('messages.upsert', async ({ messages, type }) => {
        if (type !== 'notify') return;
        
        for (const msg of messages) {
            if (!msg.message || msg.key.fromMe) continue;
            await handleIncomingMessage(msg);
        }
    });

    sock.ev.on('groups.update', async (updates) => {
        for (const update of updates) {
            if (update.participants) {
                // Handle participant changes (joins/leaves)
                logger.info({ update }, 'Group participants updated');
            }
        }
    });
}

async function handleIncomingMessage(msg) {
    try {
        const from = msg.key.remoteJid;
        const isGroup = from.endsWith('@g.us');
        const sender = msg.key.participant || from;
        const phoneNumber = sender.split('@')[0].replace(/[^0-9]/g, '');
        
        let body = '';
        if (msg.message.conversation) {
            body = msg.message.conversation;
        } else if (msg.message.extendedTextMessage) {
            body = msg.message.extendedTextMessage.text;
        } else if (msg.message.imageMessage) {
            body = '[Image] ' + (msg.message.imageMessage.caption || '');
        } else if (msg.message.documentMessage) {
            body = '[Document] ' + (msg.message.documentMessage.caption || '');
        } else {
            body = '[Unsupported message type]';
        }

        const messageData = {
            id: msg.key.id,
            from: phoneNumber,
            to: msg.key.remoteJid.replace('@c.us', '').replace('@g.us', ''),
            body: body,
            timestamp: msg.messageTimestamp,  // Unix seconds
            type: Object.keys(msg.message)[0],
            groupId: isGroup ? from : null,
            groupName: isGroup ? (msg.pushName || '') : null,
            pushname: msg.pushName || '',
            fromMe: false,
            participant: isGroup ? sender : null
        };

        // Forward to Python agent webhook
        await forwardToAgent(messageData);
    } catch (error) {
        logger.error({ error }, 'Error handling incoming message');
    }
}

async function forwardToAgent(messageData) {
    try {
        // Wrap in format expected by Python connector _parse_webhook_message
        const payload = { message: messageData };
        await axios.post(AGENT_WEBHOOK_URL, payload, {
            timeout: 10000,
            headers: { 'Content-Type': 'application/json' }
        });
    } catch (error) {
        logger.error({ error: error.message }, 'Failed to forward message to agent');
    }
}

function processMessageQueue() {
    while (messageQueue.length > 0 && isConnected) {
        const { to, message, resolve, reject } = messageQueue.shift();
        sendMessageInternal(to, message).then(resolve).catch(reject);
    }
}

async function sendMessageInternal(to, message) {
    if (!isConnected || !sock) {
        throw new Error('WhatsApp not connected');
    }

    const jid = to.includes('@') ? to : `${to}@s.whatsapp.net`;
    
    try {
        const result = await sock.sendMessage(jid, { text: message });
        return { success: true, messageId: result?.key?.id };
    } catch (error) {
        logger.error({ error, to }, 'Failed to send message');
        throw error;
    }
}

async function getGroupParticipants(groupId) {
    if (!isConnected || !sock) return [];
    
    try {
        const metadata = await sock.groupMetadata(groupId);
        return metadata.participants.map(p => ({
            id: p.id,
            name: p.notify || p.name || '',
            pushname: p.notify || p.name || '',
            isAdmin: p.admin === 'admin',
            isSuperAdmin: p.admin === 'superadmin'
        }));
    } catch (error) {
        logger.error({ error, groupId }, 'Failed to get group participants');
        return [];
    }
}

async function getGroupInfo(groupId) {
    if (!isConnected || !sock) return null;
    
    try {
        const metadata = await sock.groupMetadata(groupId);
        return {
            id: metadata.id,
            name: metadata.subject,
            subject: metadata.subject,
            description: metadata.desc,
            participants_count: metadata.participants.length
        };
    } catch (error) {
        logger.error({ error, groupId }, 'Failed to get group info');
        return null;
    }
}

// ==================== REST API ENDPOINTS ====================

app.get('/health', (req, res) => {
    res.json({ 
        status: 'ok', 
        connected: isConnected,
        my_number: myNumber,
        session: SESSION_NAME
    });
});

// Session status endpoint (matches Python connector expectation)
app.get('/session/status', authMiddleware, (req, res) => {
    res.json({
        connected: isConnected,
        me: isConnected ? { id: myNumber + '@c.us' } : null
    });
});

// Start session endpoint
app.post('/session/start', authMiddleware, async (req, res) => {
    if (!isConnected) {
        // Trigger reconnection which will generate QR
        connectToWhatsApp();
    }
    res.json({ status: 'started', qr: null });
});

// Get QR code endpoint
app.get('/session/qr', authMiddleware, (req, res) => {
    // QR is printed to console, could be enhanced to store and return
    res.json({ message: 'Check console for QR code' });
});

// Send message endpoint (matches Python connector expectation)
app.post('/messages/send', authMiddleware, async (req, res) => {
    const { to, message, type } = req.body;
    
    if (!to || !message) {
        return res.status(400).json({ error: 'Missing "to" or "message"' });
    }

    if (!isConnected) {
        // Queue message for when connected
        return new Promise((resolve, reject) => {
            messageQueue.push({ to, message, resolve, reject });
            // Timeout after 60 seconds
            setTimeout(() => reject(new Error('Connection timeout')), 60000);
        }).then(result => res.json(result))
          .catch(err => res.status(503).json({ error: err.message }));
    }

    try {
        const result = await sendMessageInternal(to, message);
        res.json(result);
    } catch (error) {
        res.status(500).json({ error: error.message });
    }
});

// Get groups list
app.get('/groups', authMiddleware, async (req, res) => {
    if (!isConnected || !sock) {
        return res.json({ groups: [] });
    }
    try {
        const groups = [];
        for (const [id, metadata] of sock.groups) {
            groups.push({
                id: id,
                name: metadata.subject,
                participants_count: metadata.participants.length
            });
        }
        res.json({ groups });
    } catch (error) {
        logger.error({ error }, 'Failed to get groups');
        res.json({ groups: [] });
    }
});

// Get group participants
app.get('/groups/:groupId/participants', authMiddleware, async (req, res) => {
    const { groupId } = req.params;
    const participants = await getGroupParticipants(groupId);
    res.json({ participants });
});

// Get group info
app.get('/groups/:groupId', authMiddleware, async (req, res) => {
    const { groupId } = req.params;
    const info = await getGroupInfo(groupId);
    res.json(info || {});
});

app.post('/logout', authMiddleware, async (req, res) => {
    if (sock) {
        await sock.logout();
        isConnected = false;
    }
    res.json({ success: true });
});

// ==================== START SERVER ====================

app.listen(PORT, () => {
    logger.info({ port: PORT }, 'Gateway server started');
    connectToWhatsApp();
});

process.on('SIGINT', async () => {
    logger.info('Shutting down...');
    if (sock) await sock.logout();
    process.exit(0);
});