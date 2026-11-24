"""
Main entry point for Noah application
"""
import sys
import logging
from pathlib import Path

# Add project to path
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("noah.main")

def main():
    """Start Noah application"""
    logger.info("Starting Noah...")
    
    try:
        from noah.core import NoahCore
        from noah.bus import BusClient
        from noah import config
        
        # Initialize core components
        noah = NoahCore()
        bus = BusClient()
        
        logger.info(f"Noah initialized: {noah.name}")
        logger.info(f"Model configured: {config.brains.local.model}")
        
        print("Noah started successfully!")
        print("Type 'quit' or press Ctrl+C to exit")
        
    except Exception as e:
        logger.error(f"Error starting Noah: {e}", exc_info=True)
        raise

if __name__ == "__main__":
    main()
