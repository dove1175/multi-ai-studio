import os,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
from multi_ai_studio.chatgpt.shared import build_sessions,PostgresCredentialVault
from multi_ai_studio.chatgpt.service import ChatGPTSessions
from multi_ai_studio.chatgpt.config import ChatGPTConfig
from multi_ai_studio.chatgpt.errors import ChatGPTError
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
class SharedOAuthConfigTests(unittest.TestCase):
 def config(self):
  import tempfile
  return ChatGPTConfig(Path(tempfile.gettempdir())/'studio-config-only-test','http://127.0.0.1:8000/auth/callback')
 def test_default_keeps_existing_file_storage(self):
  with patch.dict(os.environ,{},clear=True):self.assertIsInstance(build_sessions(self.config(),InMemoryConversationRepository()),ChatGPTSessions)
 def test_postgres_mode_never_falls_back_to_local_or_memory(self):
  for mode in ['postgres','invalid']:
   with self.subTest(mode=mode),patch.dict(os.environ,{'STUDIO_OAUTH_STORAGE':mode},clear=True),self.assertRaises(ChatGPTError):build_sessions(self.config(),InMemoryConversationRepository())
 def test_shared_key_must_be_explicit_absolute_file(self):
  with self.assertRaises(ChatGPTError):PostgresCredentialVault(MagicMock(),'relative-key')
