import { describeError, isAborted } from './api';
import { chatgptApi } from './chatgptApi';
import type { ChatGPTAccount, ChatGPTCapabilities, ChatGPTConnection } from './types';

function accountProblem(connection: ChatGPTConnection, account?: ChatGPTAccount): string | undefined {
  if (!account) {
    if (!connection.accounts.length) return 'ChatGPT 계정 로그인이 필요합니다. 설정 → 계정 연결에서 진행해 주세요.';
    return '이 브라우저에서 ChatGPT 계정을 다시 연결해 주세요.'
      + (window.location.hostname === '127.0.0.1' ? '' : ' 로그인한 127.0.0.1 주소로 접속해야 합니다.');
  }
  if (!account.connected) return 'ChatGPT에 다시 로그인해 주세요. 설정 → 계정 연결에서 진행할 수 있습니다.';
  if (!account.plan_usage_enabled) return 'ChatGPT 구독 이용 권한이 없습니다. 설정 → 계정 연결에서 권한을 다시 요청해 주세요.';
  if (!account.plan_only_confirmed) return '설정 → 계정 연결에서 이 앱의 크레딧 사용을 껐는지 확인하고 「구독 이용 설정 확인」을 눌러 주세요.';
  if (account.usage_blocked) return 'ChatGPT 이용 한도에 도달했습니다. 설정 → 계정 연결에서 한도를 확인한 뒤 다시 허용해 주세요.';
  return undefined;
}

/** Reads local status, then the official catalog only for a usable account. No AI call, no retry. */
export async function loadChatGPT(signal?: AbortSignal): Promise<{
  connection: ChatGPTConnection; capabilities: ChatGPTCapabilities; modelError: string | null;
}> {
  const connection = await chatgptApi.status(signal);
  const account = connection.accounts.find((item) => item.account_id === connection.active_account_id);
  let models: ChatGPTCapabilities['models'] = [];
  let modelError: string | null = null;
  const problem = accountProblem(connection, account);
  if (!problem && account) {
    try {
      const catalog = await chatgptApi.models(account.account_id, signal);
      if (catalog.account_id !== account.account_id) throw new Error('Account changed');
      models = catalog.models;
      if (!models.length) modelError = '이 계정에서 표시할 수 있는 ChatGPT 모델이 없습니다.';
    } catch (failure) {
      if (isAborted(failure)) throw failure;
      modelError = describeError(failure);
    }
  }
  const reason = problem ?? (modelError ? 'ChatGPT 모델 목록을 확인하지 못했습니다. ' + modelError : undefined);
  return { connection, modelError, capabilities: {
    accountId: connection.active_account_id, models, ready: !reason, ...(reason ? { reason } : {}),
  } };
}
