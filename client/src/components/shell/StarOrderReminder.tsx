import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { Bell, BellOff, BellRing } from 'lucide-react';
import clsx from 'clsx';
import { DialogFrame } from '../ui/DialogFrame';
import { SwitchTrack } from '../ui/SwitchTrack';

interface Settings {
  enabled: boolean;
  sound: boolean;
}

interface Reminder extends Settings {
  lastHour: number;
  quota: { hour: number; left: number } | null;
}

const HOUR = 3600000;
const day = (hour:number) => Math.floor((hour+2)/24);

export function StarOrderReminder({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<Reminder>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const request = useRef(0);
  const refresh = useCallback(async (settings?: Settings) => {
    const id = ++request.current;
    if (settings) setSaving(true);
    try {
      const value = settings
        ? await invoke<Reminder>('star_order_change', { settings })
        : await invoke<Reminder>('star_order_status');
      if (id === request.current) {
        setState(value);
        setError(prev => prev === 'settingsError' ? '' : prev);
      }
      return value;
    } catch {
      if (id === request.current) setError('settingsError');
    } finally {
      if (settings) setSaving(false);
    }
  }, []);

  useEffect(() => {
    const reload = () => {void refresh();};
    const tick = listen('star-order-hour', reload);
    const failure = listen('star-order-audio-error', () => setError('soundError'));
    window.addEventListener('focus', reload);
    reload();
    return () => {
      window.removeEventListener('focus', reload);
      void tick.then(f => f());
      void failure.then(f => f());
    };
  }, [refresh]);

  const hour = Math.floor(Date.now() / HOUR);
  const enabled = !!state?.enabled;
  const left = state?.quota && day(state.quota.hour) === day(hour) ? state.quota.left : null;
  const title = t('starOrders.title');
  const Icon = !enabled ? BellOff : state?.sound ? BellRing : Bell;

  function set(changes: Partial<Settings>) {
    if (state) void refresh({...state, ...changes});
  }
  function toggle(name: 'enabled' | 'sound', key: string) {
    return <button role="switch" type="button" aria-checked={!!state?.[name]} disabled={!state || saving}
      className="flex items-center justify-between gap-2 min-h-8 text-left rounded-md focus-visible:outline-2 focus-visible:outline-accent"
      onClick={() => set({[name]:!state?.[name]})}>
      <span className="font-medium">{t('starOrders.'+key)}</span>
      <SwitchTrack checked={!!state?.[name]} />
    </button>;
  }
  const text = (key:string) => t('starOrders.'+key);
  return <>
    <button type="button" title={title} aria-label={title} aria-haspopup="dialog" aria-expanded={open}
      onClick={() => { setOpen(true); void refresh(); }}
      className={clsx(
        'inline-flex shrink-0 items-center gap-1.5 px-2 h-7 rounded-md whitespace-nowrap hover:bg-bg-hover focus-visible:outline-2 focus-visible:outline-accent',
        enabled ? 'text-accent' : 'text-text-secondary',
      )}>
      <Icon className="size-4" aria-hidden />
      <span className={compact ? 'sr-only' : ''}>{text('short')}</span>
    </button>
    <DialogFrame open={open} onClose={() => setOpen(false)} title={title} width={390}
      closeLabel={t('common.close')} testId="star-order-settings">
      <div className="flex flex-col gap-1.5 text-[13px] text-text-primary">
        {toggle('enabled','enabled')}
        {state && enabled && <>
          {toggle('sound','sound')}
        </>}
        {enabled && <div className="rounded-lg p-3 bg-[var(--mp-selected-bg)] flex flex-col gap-1.5" aria-live="polite">
          <div className="flex items-center justify-between font-medium">
            <span>{text('remaining')}　{left ?? '—'}</span>
          </div>
          {left===0 && <p>{text('done')}</p>}
        </div>}
        {error && <p className="text-xs text-error" role="alert">{text(error)}</p>}
        {enabled && left!==0 && <p className="text-xs text-text-secondary leading-5">{text('background')}</p>}
      </div>
    </DialogFrame>
  </>;
}
