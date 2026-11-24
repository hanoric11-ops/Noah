"""Llama.cpp TTS engine for Noah."""

import subprocess
import time
from pathlib import Path
from typing import Dict, Any

from noah.voice_engine import Mouth


class LlamaMouth(Mouth):
    """Llama.cpp based TTS engine for Noah."""
    
    def __init__(self, model_path: str = None, gpu_layers: int = 0, 
                 n_ctx: int = 2048, temperature: float = 0.7,
                 n_threads: int = None):
        self.model_path = model_path
        self.gpu_layers = gpu_layers
        self.n_ctx = n_ctx
        self.temperature = temperature
        self.n_threads = n_threads
        self._ready = False
        self._failed = None
        
        # Check if llama.cpp is available
        try:
            import shutil
            if shutil.which('llama-cli'):
                self._ready = True
            else:
                self._failed = "llama.cpp not found in PATH"
        except Exception as e:
            self._failed = str(e)
            
    def speak_wav(self, text: str, voice_name: str = None) -> Path:
        """Convert text to speech using llama.cpp."""
        if not self._ready:
            raise RuntimeError("LlamaMouth not ready: " + str(self._failed))
            
        output_file = Path(f"data/tts_{int(time.time())}.wav")
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        try:
            cmd = [
                'llama-cli',
                '-m', self.model_path,
                '--prompt', text,
                '--temp', str(self.temperature),
                '--n-ctx', str(self.n_ctx),
                '--output', str(output_file)
            ]
            
            if self.gpu_layers > 0:
                cmd.extend(['--n-gpu-layers', str(self.gpu_layers)])
                
            if self.n_threads:
                cmd.extend(['--threads', str(self.n_threads)])
                
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            
            if result.returncode != 0:
                raise RuntimeError(f"llama.cpp failed: {result.stderr}")
                
            return output_file
            
        except Exception as e:
            raise RuntimeError(f"TTS generation failed: {str(e)}")
            
    @property
    def ready(self) -> bool:
        return self._ready
        
    @property
    def failed(self) -> str | None:
        return self._failed
        
    @property
    def voice(self) -> str:
        return "llama.cpp"
        
    @property
    def kind(self) -> str:
        return "llama"


def create_llama_mouth(config: Dict[str, Any]) -> LlamaMouth:
    """Create a LlamaMouth instance from configuration."""
    model_path = config.get('llama_model')
    gpu_layers = int(config.get('llama_gpu_layers', 0))
    n_ctx = int(config.get('llama_n_ctx', 2048))
    temperature = float(config.get('llama_temperature', 0.7))
    n_threads = config.get('llama_threads')
    
    return LlamaMouth(
        model_path=model_path,
        gpu_layers=gpu_layers,
        n_ctx=n_ctx,
        temperature=temperature,
        n_threads=n_threads
    )