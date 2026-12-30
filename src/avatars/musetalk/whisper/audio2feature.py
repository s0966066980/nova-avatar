# Portions derived from MuseTalk and Whisper.
# MuseTalk copyright (c) 2024 Tencent Music Entertainment Group; MIT License.
# Whisper copyright (c) 2022 OpenAI; MIT License.
# Modified by HongXian0903 for integration with Nova Avatar, 2026.

import math
import numpy as np
from transformers import AutoFeatureExtractor
from transformers import WhisperModel
import torch

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
weight_dtype = torch.float16 if torch.cuda.is_available() else torch.float32
class Audio2Feature():
    def __init__(self, 
                 whisper_model_type="tiny",
                 model_path="./models/whisper"):
        # self.whisper_model_type = whisper_model_type
        self.feature_extractor = AutoFeatureExtractor.from_pretrained(model_path)
        self.whisper = WhisperModel.from_pretrained(model_path)
        self.whisper = self.whisper.to(device=device, dtype=weight_dtype).eval()
        self.whisper.requires_grad_(False)

    def get_sliced_feature(self,
                           feature_array, 
                           vid_idx, 
                           audio_feat_length=[2,2],
                           fps=25):
        """
        Get sliced features based on a given index
        :param feature_array: 
        :param start_idx: the start index of the feature
        :param audio_feat_length:
        :return: 
        """
        length = len(feature_array)
        selected_feature = []
        selected_idx = []
        
        center_idx = int(vid_idx*50/fps) 
        # Keep the official MuseTalk window centered around the video frame.
        # Using only future features makes the mouth lead the matching audio.
        left_idx = center_idx - audio_feat_length[0] * 2
        right_idx = center_idx + (audio_feat_length[1] + 1) * 2
        
        for idx in range(left_idx,right_idx):
            idx = max(0, idx)
            idx = min(length-1, idx)
            x = feature_array[idx]
            selected_feature.append(x)
            selected_idx.append(idx)
        
        selected_feature = np.concatenate(selected_feature, axis=0)
        selected_feature = selected_feature.reshape(-1, 384)# 50*384
        return selected_feature,selected_idx

    def feature2chunks(self,feature_array,fps,batch_size,audio_feat_length = [2,2],start=0):
        whisper_chunks = []
        whisper_idx_multiplier = 50./fps 
        i = 0
        #print(f"video in {fps} FPS, audio idx in 50FPS")
        for _ in range(batch_size):
            # start_idx = int(i * whisper_idx_multiplier)
            # if start_idx>=len(feature_array):
            #     break
            selected_feature,selected_idx = self.get_sliced_feature(feature_array= feature_array,vid_idx = i+start,audio_feat_length=audio_feat_length,fps=fps)
            #print(f"i:{i},selected_idx {selected_idx}")
            whisper_chunks.append(selected_feature)
            i += 1
        return whisper_chunks
    
    def audio2feat_tensor(self, wav_data):
        """Extract Whisper encoder hidden states kept on device as [T, L, 384]."""
        with torch.inference_mode():
            input_feature = self.feature_extractor(
                wav_data,
                return_tensors="pt",
                sampling_rate=16000,
                # Avoid CPU log-mel slowdown caused by silero_vad setting
                # torch's process-wide thread count to 1.
                device=device.type,
            ).input_features
            input_feature = input_feature.to(device).to(weight_dtype)
            whisper_feature = self.whisper.encoder(
                input_feature, output_hidden_states=True
            ).hidden_states
            # Slice to the needed audio horizon on GPU before copying/slicing.
            needed_steps = min(
                whisper_feature[0].shape[1],
                max(16, int(math.ceil(len(wav_data) / 320.0)) + 16),
            )
            stacked = torch.stack(
                [layer[:, :needed_steps] for layer in whisper_feature], dim=2
            )
            return stacked.squeeze(0)

    def feature2chunks_tensor(
        self,
        feature_tensor,
        fps,
        batch_size,
        audio_feat_length=[2, 2],
        start=0,
    ):
        """Slice [T, L, 384] tensor into [batch_size, 50, 384] directly on device."""
        length = int(feature_tensor.shape[0])
        chunks = []
        for i in range(batch_size):
            center_idx = int((i + start) * 50 / fps)
            left_idx = center_idx - audio_feat_length[0] * 2
            right_idx = center_idx + (audio_feat_length[1] + 1) * 2
            indices = [max(0, min(length - 1, idx)) for idx in range(left_idx, right_idx)]
            idx_t = torch.tensor(indices, device=feature_tensor.device, dtype=torch.long)
            chunks.append(feature_tensor.index_select(0, idx_t).reshape(-1, 384))
        return torch.stack(chunks, dim=0)

    def audio2feat(self, wav_data): #, weight_dtype=None
        return self.audio2feat_tensor(wav_data).cpu().numpy()

    # def audio2feat(self,audio_path):
    #     # get the sample rate of the audio
    #     result = self.model.transcribe(audio_path)
    #     embed_list = []
    #     for emb in result['segments']:
    #         encoder_embeddings = emb['encoder_embeddings']
    #         encoder_embeddings = encoder_embeddings.transpose(0,2,1,3)
    #         encoder_embeddings = encoder_embeddings.squeeze(0)
    #         start_idx = int(emb['start'])
    #         end_idx = int(emb['end'])
    #         emb_end_idx = int((end_idx - start_idx)/2)
    #         embed_list.append(encoder_embeddings[:emb_end_idx])
    #     concatenated_array = np.concatenate(embed_list, axis=0)
    #     return concatenated_array

if __name__ == "__main__":
    audio_processor = Audio2Feature(model_path="../../models/whisper/whisper_tiny.pt")
    audio_path = "./test.mp3"
    array = audio_processor.audio2feat(audio_path)
    print(array.shape)
    fps = 25
    whisper_idx_multiplier = 50./fps 

    i = 0
    print(f"video in {fps} FPS, audio idx in 50FPS")
    while 1:
        start_idx = int(i * whisper_idx_multiplier)
        selected_feature,selected_idx = audio_processor.get_sliced_feature(feature_array= array,vid_idx = i,audio_feat_length=[2,2],fps=fps)
        print(f"video idx {i},\t audio idx {selected_idx},\t shape {selected_feature.shape}")
        i += 1
        if start_idx>len(array):
            break
