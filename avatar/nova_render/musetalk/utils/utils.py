# Portions derived from MuseTalk.
# Copyright (c) 2024 Tencent Music Entertainment Group.
# Licensed under the MIT License.
# Modified by HongXian0903, 2026.
# See third_party/licenses/MuseTalk-LICENSE.txt.

import os

# Get project root directory
_current_file = os.path.abspath(__file__)
_utils_dir = os.path.dirname(_current_file)
_musetalk_dir = os.path.dirname(_utils_dir)
_avatars_dir = os.path.dirname(_musetalk_dir)
_src_dir = os.path.dirname(_avatars_dir)
PROJECT_ROOT = os.path.dirname(_src_dir)


def load_all_model(
    unet_model_path=None,
    vae_type="sd-vae",
    unet_config=None,
    device=None,
):
    # Pure media/queue utilities also run in offline checks. Import model
    # classes only when inference is requested, after its assets are installed.
    try:
        from ..models.vae import VAE
        from ..models.unet import UNet, PositionalEncoding
    except (ImportError, ValueError):
        # Preserve standalone-script imports used by upstream tools.
        import sys
        parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if parent_dir not in sys.path:
            sys.path.insert(0, parent_dir)
        from models.vae import VAE
        from models.unet import UNet, PositionalEncoding

    # Use absolute paths based on project root
    if unet_model_path is None:
        unet_model_path = os.path.join(PROJECT_ROOT, "models", "musetalk", "musetalkV15", "unet.pth")
    elif not os.path.isabs(unet_model_path):
        unet_model_path = os.path.join(PROJECT_ROOT, unet_model_path)
    
    if unet_config is None:
        unet_config = os.path.join(PROJECT_ROOT, "models", "musetalk", "musetalkV15", "musetalk.json")
    elif not os.path.isabs(unet_config):
        unet_config = os.path.join(PROJECT_ROOT, unet_config)
    
    # VAE model path - use absolute path
    vae_model_path = os.path.join(PROJECT_ROOT, "models", vae_type)
    
    vae = VAE(
        model_path=vae_model_path,
    )
    print(f"load unet model from {unet_model_path}")
    unet = UNet(
        unet_config=unet_config,
        model_path=unet_model_path,
        device=device
    )
    pe = PositionalEncoding(d_model=384)
    return vae, unet, pe


def get_file_type(video_path):
    _, ext = os.path.splitext(video_path)

    if ext.lower() in ['.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff']:
        return 'image'
    elif ext.lower() in ['.avi', '.mp4', '.mov', '.flv', '.mkv']:
        return 'video'
    else:
        return 'unsupported'
