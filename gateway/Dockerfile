# WhatsApp Gateway Dockerfile
FROM node:20-alpine

WORKDIR /app

# Install system dependencies for Baileys
RUN apk add --no-cache \
    python3 \
    make \
    g++ \
    libstdc++ \
    curl

# Copy package files
COPY package*.json ./

# Install dependencies
RUN npm ci --only=production

# Copy application code
COPY . .

# Create auth directory
RUN mkdir -p auth_info

# Expose port
EXPOSE 3000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:3000/health || exit 1

# Run the gateway
CMD ["node", "index.js"]