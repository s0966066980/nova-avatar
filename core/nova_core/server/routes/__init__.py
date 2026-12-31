# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""The server's HTTP routes, in one table."""
from __future__ import annotations

from aiohttp import web

from nova_core.server import conversations
from nova_core.server.routes import attachments, chat, health, knowledge, profiles, settings, video, voice_tests, webrtc
from nova_core.server.routes.settings import llm_cloud

_DATASETS = "/api/knowledge/datasets"
_DOCUMENTS = _DATASETS + "/{dataset_id}/documents"

ROUTES = (
    ("GET", "/api/conversations", conversations.list_conversations),
    ("POST", "/api/conversations/defaults", conversations.save_defaults),
    ("POST", r"/api/conversations/{sessionid:\d+}", conversations.update_conversation),
    ("POST", r"/api/conversations/{sessionid:\d+}/clear", conversations.clear_conversation),

    # One session's media and dialogue.
    ("POST", "/offer", webrtc.offer),
    ("POST", "/human", chat.human),
    ("POST", "/interrupt_talk", chat.interrupt_talk),
    ("POST", "/clear_history", chat.clear_history),
    ("POST", "/record", video.record),
    ("GET", "/download/{filename}", video.download_record),
    ("GET", "/health", health.health_check),
    ("GET", "/api/voice-tests", voice_tests.list_voice_tests),
    ("POST", "/api/voice-tests/run", voice_tests.run_voice_test),
    ("DELETE", "/api/voice-tests", voice_tests.clear_voice_tests),

    ("GET", "/api/knowledge/status", knowledge.knowledge_status),
    ("GET", _DATASETS, knowledge.list_knowledge_datasets),
    ("POST", _DATASETS, knowledge.create_knowledge_dataset),
    ("PATCH", _DATASETS + "/{dataset_id}", knowledge.update_knowledge_dataset),
    ("DELETE", _DATASETS + "/{dataset_id}", knowledge.delete_knowledge_dataset),
    ("POST", _DATASETS + "/{dataset_id}/reindex", knowledge.reindex_knowledge_dataset),
    ("POST", "/api/knowledge/reindex-all", knowledge.reindex_all_knowledge_datasets),
    ("POST", _DATASETS + "/{dataset_id}/notes", knowledge.create_knowledge_note),
    ("GET", _DOCUMENTS, knowledge.list_knowledge_documents),
    ("POST", _DOCUMENTS, knowledge.upload_knowledge_document),
    ("PUT", _DOCUMENTS + "/{document_id}", knowledge.update_knowledge_document),
    ("DELETE", _DOCUMENTS + "/{document_id}", knowledge.delete_knowledge_document),
    ("GET", _DOCUMENTS + "/{document_id}/content", knowledge.get_knowledge_document_content),
    ("GET", _DOCUMENTS + "/{document_id}/chunks", knowledge.get_knowledge_document_chunks),
    ("POST", "/api/knowledge/test", knowledge.test_knowledge_retrieval),
    ("GET", "/api/knowledge/models", knowledge.list_knowledge_models),
    ("POST", "/api/knowledge/models/download", knowledge.download_knowledge_model),
    ("POST", "/api/knowledge/models/activate", knowledge.activate_knowledge_model),
    ("DELETE", "/api/knowledge/models/{model_id}", knowledge.delete_knowledge_model),

    ("GET", "/api/settings", settings.get_settings),
    ("GET", "/api/llm/models", settings.list_llm_models),
    ("POST", "/api/llm/model", settings.set_llm_model),
    ("PUT", "/api/llm/behavior", settings.set_llm_behavior),
    ("GET", "/api/llm/rules", settings.get_llm_rules),
    ("PUT", "/api/llm/rules", settings.set_llm_rules),
    ("POST", "/api/llm/console-model", llm_cloud.set_console_model),
    ("POST", "/api/llm/endpoints/{endpoint}/test", llm_cloud.endpoint_action),
    ("POST", "/api/llm/endpoints/{endpoint}/models", llm_cloud.endpoint_action),
    ("PUT", "/api/llm/endpoints/{endpoint}/credentials", llm_cloud.endpoint_action),
    ("DELETE", "/api/llm/endpoints/{endpoint}/credentials", llm_cloud.endpoint_action),
    ("PUT", "/api/llm/endpoints/{endpoint}/disclosure", llm_cloud.endpoint_action),
    ("GET", "/api/vad", settings.get_vad_settings),
    ("POST", "/api/vad", settings.set_vad_settings),
    ("GET", "/api/speech", settings.get_speech_settings),
    ("POST", "/api/speech/stt", settings.set_stt_settings),
    ("PUT", "/api/speech/pronunciations", settings.set_pronunciations),
    ("POST", "/api/speech/preview", settings.preview_voice),
    ("POST", "/api/settings/google_tts_voices/refresh", settings.refresh_google_tts_voices),
    ("GET", "/api/stage", settings.get_stage_settings),
    ("POST", "/api/stage", settings.set_stage_settings),

    ("POST", "/api/background", settings.select_background),
    ("GET", "/api/backgrounds", settings.get_backgrounds),
    ("POST", "/api/backgrounds", settings.upload_background),
    ("DELETE", "/api/backgrounds/{background_id}", settings.delete_background),
    ("GET", "/api/backgrounds/{background_id}/preview", settings.background_preview),
    ("GET", "/api/backgrounds/{background_id}/surround", settings.background_surround),
    ("GET", "/api/backgrounds/deleted", settings.archived_backgrounds),
    ("POST", "/api/backgrounds/deleted/{archive_name}/restore", settings.restore_archived_background),

    ("POST", "/api/avatar", settings.set_avatar),
    ("POST", "/api/avatar/quality", settings.set_mouth_quality),
    ("POST", "/api/avatar/output", settings.set_video_output),
    ("GET", "/api/avatar/weights", settings.get_musetalk_weights),
    ("POST", "/api/avatar/weights", settings.set_musetalk_weights),
    ("POST", "/api/avatar/weights/upload", settings.upload_musetalk_weights),
    ("DELETE", "/api/avatar/weights/{weights_id}", settings.remove_musetalk_weights),
    ("POST", "/api/avatar/weights/deleted/{archive_name}/restore", settings.restore_musetalk_weights),
    ("DELETE", "/api/avatar/weights/deleted/{archive_name}", settings.purge_musetalk_weights),
    ("POST", "/api/avatars/import", settings.import_avatar),
    ("GET", "/api/avatars/import/{job_id}", settings.import_avatar_status),
    ("DELETE", "/api/avatars/{avatar_id}", settings.delete_avatar),
    ("GET", "/api/avatars/{avatar_id}/preview", settings.avatar_preview),
    ("GET", "/api/avatars/{avatar_id}/scene-preview", settings.avatar_scene_preview),
    ("GET", "/api/avatars/deleted", settings.archived_avatars),
    ("POST", "/api/avatars/deleted/{archive_name}/restore", settings.restore_archived_avatar),
    ("DELETE", "/api/avatars/deleted/{archive_name}", settings.delete_archived_avatar_permanently),
)


def register_routes(app: web.Application) -> None:
    """Serve every API route; the caller adds the static frontend after them."""
    attachments.register(app)
    profiles.register_profile_routes(app)
    # ``web.get`` also answers HEAD, which ``add_route("GET", ...)`` does not.
    app.router.add_routes([
        web.get(path, handler) if method == "GET" else web.route(method, path, handler)
        for method, path, handler in ROUTES])
