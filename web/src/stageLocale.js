// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// UI strings only: never run this over replies, transcripts or previous boards.

export const STAGE_LOCALES = [
  { code: 'zh-TW', label: '繁體中文', lang: 'zh-TW' },
  { code: 'en-US', label: 'English', lang: 'en' },
  { code: 'ja-JP', label: '日本語', lang: 'ja' },
  { code: 'ko-KR', label: '한국어', lang: 'ko' },
]

const STAGE_LOCALE_CODES = new Set(STAGE_LOCALES.map((item) => item.code))

export function normalizeStageLocale(locale) {
  return STAGE_LOCALE_CODES.has(locale) ? locale : 'zh-TW'
}

const english = {
  '數字人舞台': 'Avatar stage', '數位人舞台': 'Avatar stage',
  '無法連線': 'Unable to connect',
  '第一次展示，準備這四件事': 'Four steps to prepare your first presentation',
  '先定義展示目標': 'Define the presentation goal',
  '選定一個主要情境，例如接待、導覽或常見問題。': 'Choose a primary use case, such as reception, guided tours or frequently asked questions.',
  '確認人物與聲音': 'Check the avatar and voice',
  '檢查數字人構圖、音量與嘴型，用一段短句試播。': 'Check framing, volume and lip sync with a short test sentence.',
  '安排互動與看板': 'Arrange the controls and board',
  '調整看板與麥克風位置，讓人物、字幕和條列都能閱讀。': 'Position the board and microphone so the avatar, captions and details remain visible.',
  '彩排異常情境': 'Rehearse recovery',
  '試一次關閉再開看板，下一輪對話應清掉舊項目。': 'Try hiding and reopening the board. A new turn should clear previous items.',
  'voice_unavailable': 'The selected voice is unavailable. Previous settings were kept. Please try again.',
  '選擇語言即可進入，瀏覽器會詢問麥克風權限。': 'Choose your language to enter. Your browser will ask for microphone access.',
  '準備中': 'Preparing', '收音': 'Microphone', '回答看板': 'Answer board',
  '關閉看板': 'Close board', '展開看板': 'Show board', '收合看板': 'Hide board',
  '連線中': 'Connecting', '自動收音': 'Hands-free', '自動收音・已暫停': 'Hands-free · paused',
  '按鍵收音': 'Push to talk', '點一下插話': 'Tap to interrupt',
  '已暫停收音，點一下恢復': 'Paused · tap to resume', '直接說話': 'Speak naturally',
  '放開送出': 'Release to send', '按住說話': 'Hold to speak', '預覽': 'Preview',
  '控制台預覽 · 對位置與大小，非本輪回答': 'Layout preview from the console',
  '本輪條列 · 可關閉後再展開': 'Answer details · hide and reopen anytime',
  '重試': 'Retry', '重新連線': 'Reconnect',
  '正在建立與數字人的即時通道。': 'Connecting to the avatar.',
  '連線中斷': 'Disconnected', '與數字人的通道已斷開。': 'The connection to the avatar was lost.',
  '切換呈現方式': 'Updating presentation',
  '正在準備數位人，完成後會自動重新連線。': 'Preparing the avatar. The stage will reconnect automatically.',
  '麥克風無法使用，目前為純觀看': 'Microphone unavailable. You can still watch the avatar.',
  '需要受信任的 HTTPS 連線才能使用麥克風，目前為純觀看': 'Trusted HTTPS is required for the microphone. You can still watch the avatar.',
  '需要受信任的 HTTPS 連線才能啟用麥克風，仍可使用文字與附件。': 'Trusted HTTPS is required for the microphone. Text and attachments are still available.',
  '麥克風權限未允許，請在瀏覽器設定允許麥克風，目前為純觀看': 'Microphone permission was denied. Allow microphone access in browser settings, or continue watching.',
  '麥克風權限未允許，請在瀏覽器設定允許麥克風，仍可使用文字與附件。': 'Microphone permission was denied. Allow microphone access in browser settings; text and attachments remain available.',
  '無法啟用麥克風，仍可使用文字與附件。': 'Microphone unavailable. Text and attachments are still available.',
  '點擊開啟聲音': 'Tap to enable sound',
  '數字人尚未就緒': 'Avatar not ready', '連線失敗': 'Connection failed',
  '連線已取消': 'Connection cancelled', '請重試或聯絡現場管理人員。': 'Please retry or contact the administrator.',
  '開始錄影': 'Start recording', '停止錄影': 'Stop recording', '正在匯出…': 'Exporting…',
  '下載錄影': 'Download recording', '正在下載…': 'Downloading…',
  '錄影期間請保持這個視窗在前景': 'Keep this window in the foreground while recording.',
  '正在切換語系…': 'Switching language…', '語系切換失敗，已保留原設定': 'Language switch failed. Previous settings were kept.',
  '已重新連線，已建立新的對話，先前記憶已清空': 'Reconnected to a new conversation. Previous conversation memory was cleared.',
  '舞台語系': 'Stage language',
  '啟用麥克風': 'Enable microphone',
  '匯出失敗，保留原始錄影': 'Export failed. The original recording is available.',
  'context_capacity': 'Conversation context is full. Please shorten your question or start a new conversation.',
  'pipeline_error': 'The reply could not be completed. Please try again.',
  'english_requires_whisper': 'English speech recognition is not ready yet. Please contact the administrator.',
  'english_requires_edge_tts': 'English voice output is not ready yet. Please contact the administrator.',
  'locale_requires_whisper': 'Speech recognition for this language is not ready yet. Please contact the administrator.',
  'locale_requires_edge_tts': 'Voice output for this language is not ready yet. Please contact the administrator.',
  'google_credentials_not_ready': 'Voice service is not ready yet. Please ask the administrator to check speech engine settings.',
  'llm_rate_limit': 'The cloud language service is temporarily busy. Please try again in a moment.',
  'llm_auth_error': 'The language service is not properly configured. Please ask the administrator to check settings.',
  'llm_model_not_found': 'The selected cloud model could not be reached. Please ask the administrator to check settings.',
  '請先在設定中選擇並套用數字人引擎與角色': 'The avatar is not ready yet. Please wait or contact the administrator.',
  '正在準備對話，請稍後再連線': 'Preparing conversation. Please try again shortly.',
  '正在製作或切換數位人，請稍候': 'The avatar is being prepared. Please wait.',
  '舞台使用中': 'Stage in use',
  '目前已有其他裝置正在使用舞台': 'Another device is currently using the stage.',
  '請靠近螢幕開始互動': 'Please step closer to the screen to start.',
  '您好，歡迎蒞臨！': 'Hello, welcome!',
  '請選擇您要使用的語言開始對話': 'Please choose your language to start.',
  '接管此舞台': 'Take over stage',
  '舞台已由其他裝置接管': 'Stage taken over by another device',
  '此舞台連線已中斷。如需在此裝置繼續使用，請重新接管舞台。': 'This stage connection was closed. To use the stage here, take over again.',
  '重新接管此舞台': 'Take over stage again',
  '推薦提問': 'Suggested questions',
  '重試麥克風': 'Retry microphone',
  '再試一次': 'Try again',
  '清空對話重試': 'Reset & retry',
  '關閉': 'Dismiss',
  '關閉提示': 'Dismiss notice',
  '麥克風權限未允許，請點擊網址列鎖頭允許麥克風，或改用文字／推薦提問。': 'Microphone permission denied. Allow mic access in your browser address bar, or use text / suggested questions.',
  'speech_too_short': 'That was too short. Please move closer to the mic and try again.',
  'audio_too_quiet': 'Your voice was too quiet. Please move closer and speak again.',
  'empty_transcript': 'I could not catch that clearly. Please speak again or tap a prompt.',
  'transcript_low_confidence': 'Could not recognize clearly. Please speak a bit more slowly and try again.',
  'transcript_invalid_confidence': 'Speech recognition could not be verified. Please try again.',
  'unsupported_file': 'Supported formats: PDF, JPG, PNG, WebP.',
  'page_limit': 'Up to 40 PDF pages per question. Please select a smaller page range.',
  'invalid_pages': 'Invalid page range. Use a format such as 1-3,5.',
  'file_size': 'Each file must be between 1 byte and 20 MB.',
  'reference_limit': 'Up to 4 attachments per question.',
  'encrypted_pdf': 'This PDF is encrypted. Please unlock it before uploading.',
  'session_quota': 'Session attachment limit reached (20 files / 200 MB). Remove an older file first.',
  'pixel_limit': 'Image exceeds 24 megapixels. Please resize and try again.',
  'analysis_capacity': 'Attachment analysis exceeded model capacity. Select fewer pages and retry.',
  'analysis_unreadable': 'Unable to read the page reliably. Select fewer pages or retry.',
  'vision_unavailable': 'Vision analysis is not ready yet. Try again shortly or ask in text.',
  'prompt_send_failed': 'Could not send this question right now. Please try again.',
}

const japanese = {
  '數字人舞台': 'アバターステージ', '數位人舞台': 'アバターステージ',
  '無法連線': '接続できません',
  '第一次展示，準備這四件事': '初回プレゼンテーションの準備（4ステップ）',
  '先定義展示目標': '目的を決める',
  '選定一個主要情境，例如接待、導覽或常見問題。': '受付・案内・よくある質問など、主な利用シーンを1つ選びます。',
  '確認人物與聲音': 'アバターと音声を確認',
  '檢查數字人構圖、音量與嘴型，用一段短句試播。': '構図・音量・リップシンクを短いフレーズで確認します。',
  '安排互動與看板': '操作とボードを配置',
  '調整看板與麥克風位置，讓人物、字幕和條列都能閱讀。': 'アバター・字幕・箇条書きが見やすいようボードとマイクを配置します。',
  '彩排異常情境': '復旧のテスト',
  '試一次關閉再開看板，下一輪對話應清掉舊項目。': 'ボードを閉じて開き直し、次のターンで旧項目が消えることを確認します。',
  'voice_unavailable': '選択した音声は利用できません。以前の設定を維持しました。もう一度お試しください。',
  '選擇語言即可進入，瀏覽器會詢問麥克風權限。': '言語を選択して開始します。ブラウザからマイクの許可を求められます。',
  '準備中': '準備中', '收音': 'マイク', '回答看板': '回答ボード',
  '關閉看板': 'ボードを閉じる', '展開看板': 'ボードを表示', '收合看板': 'ボードを隠す',
  '連線中': '接続中', '自動收音': 'ハンズフリー', '自動收音・已暫停': 'ハンズフリー・一時停止',
  '按鍵收音': 'プッシュトゥトーク', '點一下插話': 'タップして割り込む',
  '已暫停收音，點一下恢復': '一時停止中・タップで再開', '直接說話': 'そのままお話しください',
  '放開送出': '離して送信', '按住說話': '押しながら話す', '預覽': 'プレビュー',
  '控制台預覽 · 對位置與大小，非本輪回答': 'コンソールからのレイアウトプレビュー',
  '本輪條列 · 可關閉後再展開': '回答の詳細・いつでも開閉できます',
  '重試': '再試行', '重新連線': '再接続',
  '正在建立與數字人的即時通道。': 'アバターに接続しています。',
  '連線中斷': '切断されました', '與數字人的通道已斷開。': 'アバターとの接続が切れました。',
  '切換呈現方式': '表示を更新中',
  '正在準備數位人，完成後會自動重新連線。': 'アバターを準備しています。完了後に自動で再接続します。',
  '麥克風無法使用，目前為純觀看': 'マイクを使用できません。視聴のみ可能です。',
  '需要受信任的 HTTPS 連線才能使用麥克風，目前為純觀看': 'マイクには信頼された HTTPS 接続が必要です。視聴のみ可能です。',
  '需要受信任的 HTTPS 連線才能啟用麥克風，仍可使用文字與附件。': 'マイクには信頼された HTTPS 接続が必要です。テキストと添付ファイルは利用できます。',
  '麥克風權限未允許，請在瀏覽器設定允許麥克風，目前為純觀看': 'マイクが許可されていません。ブラウザ設定で許可するか、そのまま視聴してください。',
  '麥克風權限未允許，請在瀏覽器設定允許麥克風，仍可使用文字與附件。': 'マイクが許可されていません。ブラウザ設定で許可してください。テキストと添付は利用できます。',
  '無法啟用麥克風，仍可使用文字與附件。': 'マイクを有効にできません。テキストと添付ファイルは利用できます。',
  '點擊開啟聲音': 'タップして音声を有効化',
  '數字人尚未就緒': 'アバター準備中', '連線失敗': '接続に失敗しました',
  '連線已取消': '接続がキャンセルされました', '請重試或聯絡現場管理人員。': '再試行するか管理者へお問い合わせください。',
  '開始錄影': '録画開始', '停止錄影': '録画停止', '正在匯出…': '書き出し中…',
  '下載錄影': '録画をダウンロード', '正在下載…': 'ダウンロード中…',
  '錄影期間請保持這個視窗在前景': '録画中はこのウィンドウを前面に保ってください。',
  '正在切換語系…': '言語を切り替え中…', '語系切換失敗，已保留原設定': '言語の切り替えに失敗しました。元の設定を保持しました。',
  '已重新連線，已建立新的對話，先前記憶已清空': '新しい会話に再接続しました。以前の会話履歴はクリアされました。',
  '舞台語系': 'ステージ言語',
  '啟用麥克風': 'マイクを有効にする',
  '匯出失敗，保留原始錄影': '書き出しに失敗しました。元の録画を保持します。',
  'context_capacity': '会話コンテキストが上限に達しました。質問を短くするか新しい会話を開始してください。',
  'pipeline_error': '応答または音声合成を完了できませんでした。もう一度お試しください。',
  'english_requires_whisper': '英語の音声認識はまだ準備できていません。管理者へお問い合わせください。',
  'english_requires_edge_tts': '英語の音声出力はまだ準備できていません。管理者へお問い合わせください。',
  'locale_requires_whisper': 'この言語の音声認識はまだ準備できていません。管理者へお問い合わせください。',
  'locale_requires_edge_tts': 'この言語の音声出力はまだ準備できていません。管理者へお問い合わせください。',
  'google_credentials_not_ready': '音声サービスがまだ準備できていません。管理者に音声エンジン設定の確認を依頼してください。',
  'llm_rate_limit': 'クラウド言語サービスが混雑しています。しばらくしてからお試しください。',
  'llm_auth_error': '言語サービスの設定が正しくありません。管理者に設定確認を依頼してください。',
  'llm_model_not_found': '指定されたクラウドモデルに接続できません。管理者に設定確認を依頼してください。',
  '請先在設定中選擇並套用數字人引擎與角色': 'アバターがまだ準備できていません。しばらく待つか管理者へお問い合わせください。',
  '正在準備對話，請稍後再連線': '会話を準備しています。しばらくしてから再接続してください。',
  '正在製作或切換數位人，請稍候': 'アバターを準備しています。しばらくお待ちください。',
  '舞台使用中': 'ステージ使用中',
  '目前已有其他裝置正在使用舞台': '現在ほかの端末がステージを使用しています。',
  '請靠近螢幕開始互動': '画面に近づいて対話を始めてください',
  '您好，歡迎蒞臨！': 'いらっしゃいませ！',
  '請選擇您要使用的語言開始對話': '使用する言語を選択して会話を始めてください。',
  '接管此舞台': 'このステージを引き継ぐ',
  '舞台已由其他裝置接管': '別の端末がステージを引き継ぎました',
  '此舞台連線已中斷。如需在此裝置繼續使用，請重新接管舞台。': 'このステージ接続は終了しました。この端末で続けるには再引き継ぎを行ってください。',
  '重新接管此舞台': 'ステージを再引き継ぎ',
  '推薦提問': 'おすすめの質問',
  '重試麥克風': 'マイクを再試行',
  '再試一次': 'もう一度試す',
  '清空對話重試': '会話をリセットして再試行',
  '關閉': '閉じる',
  '關閉提示': '通知を閉じる',
  '麥克風權限未允許，請點擊網址列鎖頭允許麥克風，或改用文字／推薦提問。': 'マイクが許可されていません。アドレスバーから許可するか、テキスト／おすすめの質問をご利用ください。',
  'speech_too_short': '発話が短すぎます。マイクに近づいてもう一度お話しください。',
  'audio_too_quiet': '音声が小さすぎます。マイクに近づいてもう一度お話しください。',
  'empty_transcript': 'うまく聞き取れませんでした。もう一度話すか、質問をタップしてください。',
  'transcript_low_confidence': '音声をはっきり認識できませんでした。少しゆっくりお話しください。',
  'transcript_invalid_confidence': '音声認識を検証できませんでした。もう一度お試しください。',
  'unsupported_file': '対応形式：PDF、JPG、PNG、WebP。',
  'page_limit': '1回の質問につき PDF は最大40ページです。ページ範囲を絞ってください。',
  'invalid_pages': 'ページ範囲の形式が無効です。1-3,5 のように指定してください。',
  'file_size': '1ファイルあたり 1 byte 〜 20 MB にしてください。',
  'reference_limit': '1回の質問につき添付ファイルは最大4件です。',
  'encrypted_pdf': 'この PDF は暗号化されています。パスワードを解除してからアップロードしてください。',
  'session_quota': 'セッションの添付上限（20件 / 200 MB）に達しました。古いファイルを削除してください。',
  'pixel_limit': '画像が2400万画素を超えています。リサイズしてお試しください。',
  'analysis_capacity': '添付ファイルの解析がモデル容量を超えました。ページ数を減らして再試行してください。',
  'analysis_unreadable': 'ページを正しく読み取れませんでした。ページ数を減らすか再試行してください。',
  'vision_unavailable': '画像解析モデルの準備がまだ整っていません。しばらく待つかテキストでお尋ねください。',
  'prompt_send_failed': '現在この質問を送信できません。もう一度お試しください。',
}

const korean = {
  '數字人舞台': '아바타 스테이지', '數位人舞台': '아바타 스테이지',
  '無法連線': '연결할 수 없음',
  '第一次展示，準備這四件事': '첫 프레젠테이션 준비 (4단계)',
  '先定義展示目標': '발표 목표 정하기',
  '選定一個主要情境，例如接待、導覽或常見問題。': '안내, 투어, 자주 묻는 질문 등 주요 사용 시나리오를 선택하세요.',
  '確認人物與聲音': '아바타와 음성 확인',
  '檢查數字人構圖、音量與嘴型，用一段短句試播。': '구도, 음량, 립싱크를 짧은 문장으로 테스트하세요.',
  '安排互動與看板': '컨트롤과 보드 배치',
  '調整看板與麥克風位置，讓人物、字幕和條列都能閱讀。': '아바타, 자막, 목록이 잘 보이도록 보드와 마이크 위치를 조정하세요.',
  '彩排異常情境': '복구 테스트',
  '試一次關閉再開看板，下一輪對話應清掉舊項目。': '보드를 닫았다가 다시 열어 다음 턴에 이전 항목이 지워지는지 확인하세요.',
  'voice_unavailable': '선택한 음성을 사용할 수 없습니다. 이전 설정을 유지했습니다. 다시 시도해 주세요.',
  '選擇語言即可進入，瀏覽器會詢問麥克風權限。': '언어를 선택해 입장하세요. 브라우저가 마이크 권한을 요청합니다.',
  '準備中': '준비 중', '收音': '마이크', '回答看板': '답변 보드',
  '關閉看板': '보드 닫기', '展開看板': '보드 펼치기', '收合看板': '보드 접기',
  '連線中': '연결 중', '自動收音': '핸즈프리', '自動收音・已暫停': '핸즈프리 · 일시정지',
  '按鍵收音': '눌러서 말하기', '點一下插話': '탭하여 끼어들기',
  '已暫停收音，點一下恢復': '일시정지됨 · 탭하여 재개', '直接說話': '자연스럽게 말씀하세요',
  '放開送出': '놓아서 전송', '按住說話': '누르고 말하기', '預覽': '미리보기',
  '控制台預覽 · 對位置與大小，非本輪回答': '콘솔 레이아웃 미리보기',
  '本輪條列 · 可關閉後再展開': '답변 세부 내용 · 언제든 열고 닫을 수 있습니다',
  '重試': '다시 시도', '重新連線': '다시 연결',
  '正在建立與數字人的即時通道。': '아바타에 연결하는 중입니다.',
  '連線中斷': '연결 끊김', '與數字人的通道已斷開。': '아바타와의 연결이 끊어졌습니다.',
  '切換呈現方式': '화면 전환 중',
  '正在準備數位人，完成後會自動重新連線。': '아바타를 준비하고 있습니다. 완료되면 자동으로 다시 연결됩니다.',
  '麥克風無法使用，目前為純觀看': '마이크를 사용할 수 없습니다. 시청만 가능합니다.',
  '需要受信任的 HTTPS 連線才能使用麥克風，目前為純觀看': '마이크를 사용하려면 신뢰할 수 있는 HTTPS 연결이 필요합니다. 시청만 가능합니다.',
  '需要受信任的 HTTPS 連線才能啟用麥克風，仍可使用文字與附件。': '마이크에는 신뢰할 수 있는 HTTPS 연결이 필요합니다. 텍스트와 첨부는 사용할 수 있습니다.',
  '麥克風權限未允許，請在瀏覽器設定允許麥克風，目前為純觀看': '마이크 권한이 거부되었습니다. 브라우저 설정에서 허용하거나 시청만 계속하세요.',
  '麥克風權限未允許，請在瀏覽器設定允許麥克風，仍可使用文字與附件。': '마이크 권한이 거부되었습니다. 브라우저 설정에서 허용해 주세요. 텍스트와 첨부는 사용 가능합니다.',
  '無法啟用麥克風，仍可使用文字與附件。': '마이크를 활성화할 수 없습니다. 텍스트와 첨부 파일은 계속 사용할 수 있습니다.',
  '點擊開啟聲音': '탭하여 소리 켜기',
  '數字人尚未就緒': '아바타 준비 안 됨', '連線失敗': '연결 실패',
  '連線已取消': '연결 취소됨', '請重試或聯絡現場管理人員。': '다시 시도하거나 관리자에게 문의하세요.',
  '開始錄影': '녹화 시작', '停止錄影': '녹화 중지', '正在匯出…': '내보내는 중…',
  '下載錄影': '녹화 다운로드', '正在下載…': '다운로드 중…',
  '錄影期間請保持這個視窗在前景': '녹화 중에는 이 창을 전면에 유지하세요.',
  '正在切換語系…': '언어 전환 중…', '語系切換失敗，已保留原設定': '언어 전환에 실패했습니다. 이전 설정을 유지했습니다.',
  '已重新連線，已建立新的對話，先前記憶已清空': '새 대화로 다시 연결되었습니다. 이전 대화 기록이 초기화되었습니다.',
  '舞台語系': '스테이지 언어',
  '啟用麥克風': '마이크 켜기',
  '匯出失敗，保留原始錄影': '내보내기에 실패했습니다. 원본 녹화를 유지합니다.',
  'context_capacity': '대화 컨텍스트가 가득 찼습니다. 질문을 줄이거나 새 대화를 시작하세요.',
  'pipeline_error': '응답 또는 음성 합성을 완료하지 못했습니다. 다시 시도해 주세요.',
  'english_requires_whisper': '영어 음성 인식이 아직 준비되지 않았습니다. 관리자에게 문의하세요.',
  'english_requires_edge_tts': '영어 음성 출력이 아직 준비되지 않았습니다. 관리자에게 문의하세요.',
  'locale_requires_whisper': '이 언어의 음성 인식이 아직 준비되지 않았습니다. 관리자에게 문의하세요.',
  'locale_requires_edge_tts': '이 언어의 음성 출력이 아직 준비되지 않았습니다. 관리자에게 문의하세요.',
  'google_credentials_not_ready': '음성 서비스가 아직 준비되지 않았습니다. 관리자에게 음성 엔진 설정 확인을 요청하세요.',
  'llm_rate_limit': '클라우드 언어 서비스가 일시적으로 혼잡합니다. 잠시 후 다시 시도하세요.',
  'llm_auth_error': '언어 서비스가 올바르게 설정되지 않았습니다. 관리자에게 설정 확인을 요청하세요.',
  'llm_model_not_found': '지정한 클라우드 모델에 연결할 수 없습니다. 관리자에게 설정 확인을 요청하세요.',
  '請先在設定中選擇並套用數字人引擎與角色': '아바타가 아직 준비되지 않았습니다. 잠시 기다리거나 관리자에게 문의하세요.',
  '正在準備對話，請稍後再連線': '대화를 준비하고 있습니다. 잠시 후 다시 연결하세요.',
  '正在製作或切換數位人，請稍候': '아바타를 준비하고 있습니다. 잠시만 기다려 주세요.',
  '舞台使用中': '스테이지 사용 중',
  '目前已有其他裝置正在使用舞台': '현재 다른 기기에서 스테이지를 사용하고 있습니다.',
  '請靠近螢幕開始互動': '화면에 가까이 다가가 대화를 시작하세요',
  '您好，歡迎蒞臨！': '안녕하세요, 환영합니다!',
  '請選擇您要使用的語言開始對話': '사용하실 언어를 선택해 대화를 시작해 주세요.',
  '接管此舞台': '이 스테이지 이어받기',
  '舞台已由其他裝置接管': '다른 기기에서 스테이지를 이어받았습니다',
  '此舞台連線已中斷。如需在此裝置繼續使用，請重新接管舞台。': '이 스테이지 연결이 종료되었습니다. 이 기기에서 계속하려면 다시 이어받으세요.',
  '重新接管此舞台': '스테이지 다시 이어받기',
  '推薦提問': '추천 질문',
  '重試麥克風': '마이크 다시 시도',
  '再試一次': '다시 시도',
  '清空對話重試': '대화 초기화 후 재시도',
  '關閉': '닫기',
  '關閉提示': '알림 닫기',
  '麥克風權限未允許，請點擊網址列鎖頭允許麥克風，或改用文字／推薦提問。': '마이크 권한이 거부되었습니다. 주소창에서 허용하거나 텍스트 / 추천 질문을 이용하세요.',
  'speech_too_short': '말씀이 너무 짧습니다. 마이크에 가까이 대고 다시 말씀해 주세요.',
  'audio_too_quiet': '목소리가 너무 작습니다. 마이크에 가까이 대고 다시 말씀해 주세요.',
  'empty_transcript': '잘 알아듣지 못했습니다. 다시 말씀하시거나 추천 질문을 탭하세요.',
  'transcript_low_confidence': '음성을 명확히 인식하지 못했습니다. 조금 천천히 다시 말씀해 주세요.',
  'transcript_invalid_confidence': '음성 인식을 검증할 수 없습니다. 다시 시도해 주세요.',
  'unsupported_file': '지원 형식: PDF, JPG, PNG, WebP.',
  'page_limit': '질문당 PDF는 최대 40페이지까지 지원합니다. 더 작은 범위를 선택하세요.',
  'invalid_pages': '페이지 범위 형식이 올바르지 않습니다. 예: 1-3,5',
  'file_size': '파일 크기는 1 byte ~ 20 MB여야 합니다.',
  'reference_limit': '질문당 최대 4개의 첨부 파일만 지원합니다.',
  'encrypted_pdf': '암호화된 PDF입니다. 암호를 해제한 후 업로드하세요.',
  'session_quota': '세션 첨부 한도(20개 / 200 MB)에 도달했습니다. 이전 파일을 먼저 삭제하세요.',
  'pixel_limit': '이미지 해상도가 2400만 화소를 초과합니다. 크기를 줄여 다시 시도하세요.',
  'analysis_capacity': '첨부 파일 분석이 모델 용량을 초과했습니다. 페이지 수를 줄여 다시 시도하세요.',
  'analysis_unreadable': '페이지를 안정적으로 읽을 수 없습니다. 페이지 수를 줄이거나 다시 시도하세요.',
  'vision_unavailable': '시각 분석 모델이 아직 준비되지 않았습니다. 잠시 후 다시 시도하거나 텍스트로 질문하세요.',
  'prompt_send_failed': '지금은 질문을 전송할 수 없습니다. 다시 시도해 주세요.',
}

const chineseErrors = {
  context_capacity: 'Context 容量不足，請縮短問題或重新建立對話。',
  pipeline_error: '回覆或語音合成失敗，請再試一次。',
  voice_unavailable: '所選聲音暫時無法使用，已保留原設定，請重試。',
  english_requires_whisper: '英文語音辨識尚未就緒，請聯絡管理人員。',
  english_requires_edge_tts: '英文語音輸出尚未就緒，請聯絡管理人員。',
  locale_requires_whisper: '此語系的語音辨識尚未就緒，請聯絡管理人員。',
  locale_requires_edge_tts: '此語系的語音輸出尚未就緒，請聯絡管理人員。',
  google_credentials_not_ready: '語音服務尚未就緒，請管理員檢查語音引擎設定。',
  llm_rate_limit: '雲端對話服務目前請求過多或已達免費額度上限，請稍候再試。',
  llm_auth_error: '雲端對話服務憑證無效或未設定，請管理員檢查伺服器設定。',
  llm_model_not_found: '找不到指定的雲端對話模型，請管理員檢查模型設定。',
  speech_too_short: '說話時間太短，請靠近麥克風再試一次。',
  audio_too_quiet: '聲音較小未能辨識，請靠近麥克風再說一次。',
  empty_transcript: '剛剛沒有聽清楚，請再說一次或點選推薦提問。',
  transcript_low_confidence: '語音辨識不清楚，請放慢語速再說一次。',
  transcript_invalid_confidence: '語音辨識異常，請再說一次。',
  unsupported_file: '僅支援 PDF、JPG、PNG、WebP 檔案格式。',
  page_limit: 'PDF 每輪最多 40 頁，請選取較小的頁碼範圍。',
  invalid_pages: '頁碼格式無效，請使用例如 1-3,5。',
  file_size: '單檔大小須為 1 byte 至 20 MB。',
  reference_limit: '每輪最多可參考 4 個附件。',
  encrypted_pdf: '此 PDF 已加密，請先解除密碼保護後再上傳。',
  session_quota: '本場附件已達上限（20 個／200 MB），請先移除舊檔案。',
  pixel_limit: '圖片解析度超過 2400 萬像素，請縮小後再試。',
  analysis_capacity: '檔案分析超出模型容量，請減少頁碼範圍後重試。',
  analysis_unreadable: '無法可靠讀取頁面內容，請改選較小頁碼範圍或重試。',
  vision_unavailable: '視覺分析模型尚未就緒，請稍後再試或改用純文字提問。',
  prompt_send_failed: '暫時無法送出此問題，請再試一次。',
}

const LOCALE_TABLES = {
  'zh-TW': chineseErrors,
  'en-US': english,
  'ja-JP': japanese,
  'ko-KR': korean,
}

const TTS_ERROR_MESSAGES = {
  'zh-TW': '回覆語音合成或播放失敗，請再試一次。',
  'en-US': 'Voice synthesis or playback failed. Please try again.',
  'ja-JP': '音声の合成または再生に失敗しました。もう一度お試しください。',
  'ko-KR': '음성 합성 또는 재생에 실패했습니다. 다시 시도해 주세요.',
}

const EXPORT_PROGRESS_TEMPLATES = {
  'zh-TW': (progress) => `正在匯出 ${progress}%`,
  'en-US': (progress) => `Exporting ${progress}%`,
  'ja-JP': (progress) => `書き出し中 ${progress}%`,
  'ko-KR': (progress) => `내보내는 중 ${progress}%`,
}

const EXPORT_FAILED_TEMPLATES = {
  'zh-TW': (message) => `匯出失敗，保留原始錄影：${message}`,
  'en-US': () => 'Export failed. The original recording is available.',
  'ja-JP': () => '書き出しに失敗しました。元の録画を保持します。',
  'ko-KR': () => '내보내기에 실패했습니다. 원본 녹화를 유지합니다.',
}

const ITEM_COUNT_FORMATTERS = {
  'zh-TW': (count) => `${count} 項`,
  'en-US': (count) => `${count} ${count === 1 ? 'item' : 'items'}`,
  'ja-JP': (count) => `${count} 件`,
  'ko-KR': (count) => `${count}개`,
}

const REVERSE_KEY_MAP = new Map()
for (const table of [english, japanese, korean]) {
  for (const [key, value] of Object.entries(table)) {
    if (!REVERSE_KEY_MAP.has(value)) REVERSE_KEY_MAP.set(value, key)
  }
}

export function stageText(text, locale = 'zh-TW') {
  const target = normalizeStageLocale(locale)
  if (/^(tts_error|playback_error)/.test(text)) {
    return TTS_ERROR_MESSAGES[target]
  }
  const exportMatch = /^export_progress:(\d+)$/.exec(String(text || ''))
  if (exportMatch) {
    return EXPORT_PROGRESS_TEMPLATES[target](exportMatch[1])
  }
  const canonicalKey = REVERSE_KEY_MAP.get(text) || text
  const table = LOCALE_TABLES[target]
  return table[canonicalKey] || table[text] || canonicalKey
}

export function stageExportProgress(progress, locale = 'zh-TW') {
  const formatter = EXPORT_PROGRESS_TEMPLATES[normalizeStageLocale(locale)]
  return formatter(progress)
}

export function stageExportFailed(message, locale = 'zh-TW') {
  const formatter = EXPORT_FAILED_TEMPLATES[normalizeStageLocale(locale)]
  return formatter(message)
}

export function stageErrorGuidance(code, locale = 'zh-TW') {
  const key = String(code || 'pipeline_error')
  if (key === 'mic_permission_denied') {
    return {
      message: stageText('麥克風權限未允許，請點擊網址列鎖頭允許麥克風，或改用文字／推薦提問。', locale),
      actionKind: 'retry_mic',
      actionLabel: stageText('重試麥克風', locale)
    }
  }
  if (key === 'mic_insecure_context') {
    return {
      message: stageText('需要受信任的 HTTPS 連線才能啟用麥克風，仍可使用文字與附件。', locale),
      actionKind: 'dismiss',
      actionLabel: stageText('關閉', locale)
    }
  }
  if (key === 'mic_unavailable') {
    return {
      message: stageText('無法啟用麥克風，仍可使用文字與附件。', locale),
      actionKind: 'retry_mic',
      actionLabel: stageText('重試麥克風', locale)
    }
  }
  if (['speech_too_short', 'audio_too_quiet', 'empty_transcript', 'transcript_low_confidence', 'transcript_invalid_confidence'].includes(key)) {
    return {
      message: stageText(key, locale),
      actionKind: 'retry_speech',
      actionLabel: stageText('再試一次', locale)
    }
  }
  if (key === 'context_capacity') {
    return {
      message: stageText(key, locale),
      actionKind: 'reset_conversation',
      actionLabel: stageText('清空對話重試', locale)
    }
  }
  if (['unsupported_file', 'page_limit', 'invalid_pages', 'file_size', 'reference_limit', 'encrypted_pdf', 'session_quota', 'pixel_limit', 'analysis_capacity', 'analysis_unreadable', 'vision_unavailable', 'google_credentials_not_ready', 'llm_rate_limit', 'llm_auth_error', 'llm_model_not_found'].includes(key)) {
    return {
      message: stageText(key, locale),
      actionKind: 'dismiss',
      actionLabel: stageText('關閉', locale)
    }
  }
  return {
    message: stageText(key, locale),
    actionKind: 'reconnect_or_retry',
    actionLabel: stageText('再試一次', locale)
  }
}

export function stageItemCount(count, locale = 'zh-TW') {
  const formatter = ITEM_COUNT_FORMATTERS[normalizeStageLocale(locale)]
  return formatter(count)
}
