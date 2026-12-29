import os
import torch

# Try relative imports first (when used as a module)
# Fall back to absolute imports (when run as a script)
try:
    from ..models.vae import VAE
    from ..models.unet import UNet, PositionalEncoding
except (ImportError, ValueError):
    # Add parent directory to path for absolute imports
    import sys
    current_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(current_dir)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
    from models.vae import VAE
    from models.unet import UNet, PositionalEncoding

# Get project root directory
_current_file = os.path.abspath(__file__)
_utils_dir = os.path.dirname(_current_file)
_musetalk_dir = os.path.dirname(_utils_dir)
_avatars_dir = os.path.dirname(_musetalk_dir)
_src_dir = os.path.dirname(_avatars_dir)
PROJECT_ROOT = os.path.dirname(_src_dir)


def load_sd_vae_model(
    vae_type="sd-vae",
    *,
    device=None,
    use_float16=False,
    encoder_only=False,
):
    vae_model_path = os.path.join(PROJECT_ROOT, "models", vae_type)
    vae = VAE(
        model_path=vae_model_path,
    )
    if encoder_only:
        vae.drop_decoder()
    if device is not None:
        vae.device = torch.device(device)
        vae.vae = vae.vae.to(vae.device)
    if use_float16:
        vae.vae = vae.vae.half()
        vae._use_float16 = True
    return vae


def load_unet_model(
    unet_model_path=None,
    unet_config=None,
    *,
    device=None,
    use_float16=False,
):
    if unet_model_path is None:
        unet_model_path = os.path.join(PROJECT_ROOT, "models", "musetalk", "musetalkV15", "unet.pth")
    elif not os.path.isabs(unet_model_path):
        unet_model_path = os.path.join(PROJECT_ROOT, unet_model_path)

    if unet_config is None:
        unet_config = os.path.join(PROJECT_ROOT, "models", "musetalk", "musetalkV15", "musetalk.json")
    elif not os.path.isabs(unet_config):
        unet_config = os.path.join(PROJECT_ROOT, unet_config)

    print(f"load unet model from {unet_model_path}")
    unet = UNet(
        unet_config=unet_config,
        model_path=unet_model_path,
        use_float16=use_float16,
        device=device,
    )
    if device is not None:
        unet.model = unet.model.to(torch.device(device))
    return unet


def load_all_model(
    unet_model_path=None,
    vae_type="sd-vae",
    unet_config=None,
    device=None,
):
    vae = load_sd_vae_model(vae_type=vae_type, device=device)
    unet = load_unet_model(
        unet_model_path=unet_model_path,
        unet_config=unet_config,
        device=device,
    )
    pe = PositionalEncoding(d_model=384)
    return vae, unet, pe
