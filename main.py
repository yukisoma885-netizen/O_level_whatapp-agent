"""
Main entry point for Ralph GCE Agent.
Runs the FastAPI webhook server and background prospection tasks.
"""

import os
import asyncio
import logging
import signal
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request, BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse
import uvicorn

from config import get_config, setup_logging
from agent import get_agent, RalphAgent
from whatsapp_connector import WhatsAppMessage

# Setup logging
setup_logging()
logger = logging.getLogger(__name__)

# Global agent instance
agent: Optional[RalphAgent] = None
prospection_task: Optional[asyncio.Task] = None
animation_task: Optional[asyncio.Task] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    global agent, prospection_task, animation_task
    
    logger.info("Starting Ralph GCE Agent application...")
    
    # Initialize agent
    agent = get_agent()
    started = await agent.start()
    
    if not started:
        logger.error("Failed to start agent")
        yield
        return
    
    # Start background tasks
    prospection_task = asyncio.create_task(run_prospection_loop())
    animation_task = asyncio.create_task(run_animation_loop())
    
    logger.info("Application startup complete")
    
    yield
    
    # Shutdown
    logger.info("Shutting down...")
    if prospection_task:
        prospection_task.cancel()
    if animation_task:
        animation_task.cancel()
    await agent.stop()
    logger.info("Shutdown complete")


app = FastAPI(
    title="Ralph GCE Agent",
    description="WhatsApp AI Agent for Cameroon GCE Students",
    version="1.0.0",
    lifespan=lifespan
)


@app.get("/")
async def root():
    """Health check endpoint."""
    return {
        "status": "ok",
        "agent": "Ralph GCE Agent",
        "version": "1.0.0"
    }


@app.get("/health")
async def health():
    """Detailed health check."""
    if not agent:
        return JSONResponse(
            status_code=503,
            content={"status": "starting", "agent_ready": False}
        )
    
    stats = agent.get_stats()
    return {
        "status": "healthy",
        "agent_ready": True,
        "stats": stats
    }


@app.get("/stats")
async def stats():
    """Get agent statistics."""
    if not agent:
        raise HTTPException(status_code=503, detail="Agent not ready")
    return agent.get_stats()


@app.post("/webhook")
async def webhook(request: Request, background_tasks: BackgroundTasks):
    """Receive WhatsApp webhook from gateway."""
    if not agent:
        raise HTTPException(status_code=503, detail="Agent not ready")
    
    try:
        payload = await request.json()
        logger.debug(f"Webhook received: {payload}")
        
        # Process in background to return quickly
        background_tasks.add_task(agent.whatsapp.handle_webhook, payload)
        
        return {"status": "accepted"}
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@app.post "/prospection/trigger")
async def trigger_prospection(background_tasks: BackgroundTasks):
    """Manually trigger a prospection cycle."""
    if not agent:
        raise HTTPException(status_code=503, detail="Agent not ready")
    
    background_tasks.add_task(agent.run_prospection_cycle)
    return {"status": "triggered"}


@app.post "/animation/trigger")
async def trigger_animation(background_tasks: BackgroundTasks):
    """Manually trigger community animation."""
    if not agent:
        raise HTTPException(status_code=503, detail="Agent not ready")
    
    background_tasks.add_task(agent.periodic_animation)
    return {"status": "triggered"}


async def run_prospection_loop():
    """Background task: run prospection cycles periodically."""
    config = get_config()
    interval = config.PROSPECTION_INTERVAL_MINUTES * 60  # Convert to seconds
    
    logger.info(f"Prospection loop started (interval: {config.PROSPECTION_INTERVAL_MINUTES} min)")
    
    while True:
        try:
            await asyncio.sleep(interval)
            if agent and agent._running:
                logger.info("Running scheduled prospection cycle")
                await agent.run_prospection_cycle()
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"Prospection loop error: {e}")
            await asyncio.sleep(60)  # Wait before retry


async def run_animation_loop():
    """Background task: run community animation periodically."""
    config = get_config()
    interval = config.ANIMATION_INTERVAL_MINUTES * 60  # Convert to seconds
    
    logger.info(f"Animation loop started (interval: {config.ANIMATION_INTERVAL_MINUTES} min)")
    
    while True:
        try:
            await asyncio.sleep(interval)
            if agent and agent._running:
                logger.info("Running scheduled community animation")
                await agent.periodic_animation()
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"Animation loop error: {e}")
            await asyncio.sleep(60)


def main():
    """Main entry point for direct execution."""
    config = get_config()
    
    uvicorn.run(
        "main:app",
        host=config.HOST,
        port=config.PORT,
        reload=config.DEBUG,
        log_level=config.LOG_LEVEL.lower()
    )


if __name__ == "__main__":
    main()