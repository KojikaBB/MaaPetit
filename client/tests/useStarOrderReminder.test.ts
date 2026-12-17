import { expect, it, vi } from 'vitest';

const host = vi.hoisted(() => ({
  listen: vi.fn().mockResolvedValue(() => {}),
  invoke: vi.fn().mockResolvedValue(undefined),
  dispatch: vi.fn(),
  master: { enabled: true },
  app: {
    explorationSettings: { AssistStarOrder: true, starOrderMuted: true },
    externalNotification: {
      delivery: { enable: true },
      configs: [{ id: 'test', type: 'customWebhook', url: 'https://example.invalid' }],
    },
  },
}));
vi.mock('react', () => ({ useEffect: (run: () => void) => run() }));
vi.mock('@tauri-apps/api/event', () => ({ listen: host.listen }));
vi.mock('@tauri-apps/api/core', () => ({ invoke: host.invoke }));
vi.mock('@/types/exploration', () => ({ canRemindStarOrder: true }));
vi.mock('@/services/explorationService', () => ({
  useExplorationStore: Object.assign((select: (s: typeof host.master) => unknown) => select(host.master), { getState: () => host.master }),
}));
vi.mock('@/stores/appStore', () => ({
  useAppStore: Object.assign((select: (s: typeof host.app) => unknown) => select(host.app), { getState: () => host.app }),
}));
vi.mock('@/i18n', () => ({ default: { t: (key: string) => key } }));
vi.mock('@/utils/weixinSession', () => ({ automaticWeixin: () => null }));
vi.mock('@/utils/sendExternalNotification', () => ({ dispatchExternalNotification: host.dispatch }));
vi.mock('@/utils/logger', () => ({ loggers: {} }));

import { useStarOrderReminder } from '@/utils/useStarOrderReminder';

it('sends only in the first minute of the requested hour, even if a WebView event arrives late', async () => {
  useStarOrderReminder();
  const [, receive] = host.listen.mock.calls.find(([event]) => event === 'star-order-hour')!;
  const now = vi.spyOn(Date, 'now');
  const hourStart = Date.UTC(2026, 0, 1, 12);
  const event = { payload: hourStart / 3_600_000 };
  try {
    for (const offset of [-1, 60_000, 600_000, 3_600_000]) {
      now.mockReturnValue(hourStart + offset);
      await receive(event);
    }
    expect(host.dispatch).not.toHaveBeenCalled();
    now.mockReturnValue(Date.UTC(2026, 0, 1, 12, 0, 59, 999));
    await receive(event);
    expect(host.dispatch).toHaveBeenCalledTimes(1);
  } finally {
    now.mockRestore();
  }
});
