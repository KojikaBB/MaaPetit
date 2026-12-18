import { beforeEach, expect, it, vi } from 'vitest';

const host = vi.hoisted(() => ({
  listen: vi.fn().mockResolvedValue(() => {}),
  invoke: vi.fn().mockResolvedValue(undefined),
  submit: vi.fn().mockResolvedValue({ outcome: 'accepted' }),
  cancel: vi.fn().mockResolvedValue(undefined),
  begin: vi.fn(),
  master: { enabled: true },
  app: {
    explorationSettings: { AssistStarOrder: true, starOrderMuted: true },
    externalNotification: { delivery: { enable: true } },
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

vi.mock('@/components/app/subscriptionNotifications/subscriptionNotification', () => ({
  beginSubscriptionNotification: host.begin,
}));
vi.mock('@/utils/logger', () => ({ loggers: {} }));

import { useStarOrderReminder } from '@/utils/useStarOrderReminder';

beforeEach(() => { vi.clearAllMocks(); });

function subscribe() {
  useStarOrderReminder();
  return host.listen.mock.calls.find(([event]) => event === 'star-order-hour')![1];
}

it('does not request recipients when automatic delivery is disabled or send without a plan', async () => {
  const receive = subscribe();
  const now = vi.spyOn(Date, 'now').mockReturnValue(3_600_000);
  try {
    host.app.externalNotification.delivery.enable = false;
    await receive({ payload: 1 });
    expect(host.begin).not.toHaveBeenCalled();
    host.app.externalNotification.delivery.enable = true;
    host.begin.mockResolvedValueOnce(null);
    await receive({ payload: 1 });
    expect(host.begin).toHaveBeenCalledExactlyOnceWith('starOrder');
    expect(host.submit).not.toHaveBeenCalled();
  } finally {
    host.app.externalNotification.delivery.enable = true;
    now.mockRestore();
  }
});

it('sends only in the first minute of the requested hour, even if a WebView event arrives late', async () => {
  host.begin.mockResolvedValue({ submit: host.submit, cancel: host.cancel });
  const receive = subscribe();
  const now = vi.spyOn(Date, 'now');
  const hourStart = Date.UTC(2026, 0, 1, 12);
  const event = { payload: hourStart / 3_600_000 };
  try {
    for (const offset of [-1, 60_000, 600_000, 3_600_000]) {
      now.mockReturnValue(hourStart + offset);
      await receive(event);
    }
    expect(host.begin).not.toHaveBeenCalled();
    now.mockReturnValue(Date.UTC(2026, 0, 1, 12, 0, 59, 999));
    await receive(event);
    expect(host.begin).toHaveBeenCalledWith('starOrder');
    expect(host.submit).toHaveBeenCalledExactlyOnceWith(
      'residentAssist.features.AssistStarOrder.title', 'residentAssist.features.AssistStarOrder.message',
    );
    expect(host.cancel).toHaveBeenCalledTimes(1);
  } finally {
    now.mockRestore();
  }
});

it('rechecks F9 and expiry after the host captures recipients, releasing unused plans', async () => {
  const receive = subscribe();
  const now = vi.spyOn(Date, 'now').mockReturnValue(3_600_000);
  const submit = vi.fn();
  const cancel = vi.fn();
  try {
    for (const change of [() => { host.master.enabled = false; }, () => now.mockReturnValue(3_660_000)]) {
      host.master.enabled = true;
      host.begin.mockImplementationOnce(async () => { change(); return { submit, cancel }; });
      await receive({ payload: 1 });
    }
    expect(submit).not.toHaveBeenCalled();
    expect(cancel).toHaveBeenCalledTimes(2);
  } finally {
    host.master.enabled = true;
    now.mockRestore();
  }
});
