import { useEffect, useState } from 'react'
import { ArrowRight, BellRing, LogOut, MapPin, Phone, PlayCircle, Sprout } from 'lucide-react'
import { demoLogin, getAccount, getCurrentPosition, listCrops, logout, savePreferences, sendCode, verifyCode } from '../api/client.js'
import { LanguageSelect } from '../components/Sidebar.jsx'
import { Button, INPUT_CLASS, Loading } from '../components/ui.jsx'
import { useLanguage } from '../i18n/LanguageContext.jsx'
import { CropForm } from './ProfileScreen.jsx'

const SESSION = 'dharrakshak.session'

function Login({ onLogin }) {
  const { t } = useLanguage()
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event, resend = false) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const number = '+91' + phone
      if (!sent || resend) {
        await sendCode(number)
        setCode('')
        setSent(true)
      } else {
        const result = await verifyCode(number, code)
        sessionStorage.setItem(SESSION, result.token)
        onLogin()
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function demo() {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const result = await demoLogin()
      sessionStorage.setItem(SESSION, result.token)
      onLogin()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="leaf-pattern flex min-h-dvh flex-col bg-gradient-to-br from-[#112f20] via-forest to-moss p-5">
      <div className="flex items-center justify-end gap-2">
        <LanguageSelect dark />
        <button type="button" disabled={busy} onClick={demo}
          className="flex items-center gap-1.5 rounded-full bg-leaf px-4 py-1.5 text-sm font-bold text-forest shadow-sm hover:bg-cream disabled:opacity-60">
          <PlayCircle className="size-4" aria-hidden />{t('demo_login')}
        </button>
      </div>
      <div className="m-auto w-full max-w-md py-8">
        <div className="mb-7 flex items-center justify-center gap-3 text-2xl font-extrabold text-cream">
          <Sprout className="size-10 rounded-xl bg-leaf p-2 text-forest" />{t('app_name')}
        </div>
        <form onSubmit={submit} className="rounded-3xl bg-cream p-6 shadow-2xl sm:p-9">
          <h1 className="text-2xl font-extrabold text-forest">{t(sent ? 'otp_enter' : 'phone_login')}</h1>
          <p className="mt-2 mb-6 text-sm leading-relaxed text-muted">
            {sent ? t('otp_sent') + ' +91 ' + phone : t('otp_intro')}
          </p>
          {sent ? (
            <input key="otp" className={INPUT_CLASS + ' text-center text-xl tracking-widest'} aria-label={t('otp_enter')}
              inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{4,10}" required autoFocus
              value={code} onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 10))} />
          ) : (
            <label className="block text-sm font-bold text-forest">
              {t('mobile_number')}
              <span className="mt-2 flex items-center gap-3 rounded-xl border border-forest/20 bg-white px-4 py-3 focus-within:ring-2 focus-within:ring-moss">
                <Phone className="size-4" />+91
                <input type="tel" autoComplete="tel-national" required pattern="[6-9][0-9]{9}"
                  className="min-w-0 flex-1 border-l border-forest/20 pl-3 text-base font-medium outline-none"
                  placeholder="98765 43210" value={phone} onChange={e => {
                    const digits = e.target.value.replace(/\D/g, '')
                    setPhone(digits.length === 12 && digits.startsWith('91') ? digits.slice(2) : digits.slice(0, 10))
                  }} />
              </span>
            </label>
          )}
          {error && <p role="alert" className="mt-3 text-sm text-rust">{error}</p>}
          <Button type="submit" disabled={busy} className="mt-5 w-full !py-3">
            {busy ? t('loading') : t(sent ? 'otp_verify' : 'otp_send')} <ArrowRight className="size-4" />
          </Button>
          {sent && <div className="mt-4 flex justify-between text-sm font-semibold text-moss">
            <button type="button" disabled={busy} onClick={() => { setSent(false); setError('') }}>{t('phone_change')}</button>
            <button type="button" disabled={busy} onClick={event => submit(event, true)}>{t('otp_again')}</button>
          </div>}
        </form>
        <a href="tel:+19807464169" className="mt-7 block text-center text-sm text-cream">
          {t('helpline_title')} <strong className="block py-1 text-lg">+1 980 746 4169</strong>
          <span className="text-xs text-cream/80">{t('helpline_trial')}</span>
        </a>
      </div>
    </main>
  )
}

function LocationForm({ account, onSave }) {
  const { t } = useLanguage()
  const [village, setVillage] = useState(account.village)
  const [sms, setSms] = useState(Boolean(account.sms))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function save(mode) {
    setBusy(true)
    setError('')
    try {
      let data = { sms: false }
      if (mode === 'gps') data = { ...await getCurrentPosition(), sms }
      if (mode === 'village') data = { village, sms }
      if (mode === 'keep') data = { latitude: account.latitude, longitude: account.longitude, village, sms }
      onSave(await savePreferences(data))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="mx-auto mt-10 max-w-lg rounded-3xl bg-white p-6 shadow-sm sm:p-9">
      <MapPin className="mb-4 size-12 rounded-2xl bg-tint p-3 text-moss" />
      <h1 className="text-2xl font-bold text-forest">{t('nearby_alerts')}</h1>
      <p className="my-4 text-sm text-muted">{t('location_explain')}</p>
      <fieldset disabled={busy} className="grid gap-4">
        {account.demo ? <p className="rounded-xl bg-goldtint p-3 text-sm text-forest">{t('demo_note')}</p> : <>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1 accent-moss" checked={sms} onChange={e => setSms(e.target.checked)} />
            {t('sms_optin')}
          </label>
          {!account.sms_available && <p className="text-xs text-muted">{t('alerts_trial')}</p>}
        </>}
        <Button icon={MapPin} onClick={() => save('gps')}>{t('use_my_location')}</Button>
        <label className="text-sm font-semibold">{t('village_district')}
          <input className={INPUT_CLASS + ' mt-2'} value={village} onChange={e => setVillage(e.target.value)} />
        </label>
        {village.trim() && <Button variant="secondary" onClick={() => save('village')}>{t('save_changes')}</Button>}
        {account.latitude != null && !account.village && !village.trim() &&
          <Button variant="secondary" onClick={() => save('keep')}>{t('keep_gps')}</Button>}
        <Button variant="ghost" onClick={() => save('off')}>{t(account.latitude == null ? 'skip_location' : 'disable_alerts')}</Button>
      </fieldset>
      {busy && <Loading />}
      {error && <p role="alert" className="text-sm text-rust">{error}</p>}
    </section>
  )
}

export default function Account({ Workspace }) {
  const { t } = useLanguage()
  const [signedIn, setSignedIn] = useState(() => !!sessionStorage.getItem(SESSION))
  const [account, setAccount] = useState(null)
  const [crop, setCrop] = useState(null)
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState('')

  function clear() {
    sessionStorage.removeItem(SESSION)
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith('chat.')) sessionStorage.removeItem(key)
    }
    sessionStorage.removeItem('dharrakshak.crop')
    setSignedIn(false)
    setAccount(null)
    setCrop(null)
    setEditing(false)
    setError('')
  }

  useEffect(() => {
    if (!signedIn) return
    let active = true
    window.addEventListener('session-ended', clear)
    Promise.all([getAccount(), listCrops()]).then(([user, crops]) => {
      if (!active) return
      const saved = sessionStorage.getItem('dharrakshak.crop')
      setCrop(crops.some(c => c.profile.crop_id === saved) ? saved : crops[0]?.profile.crop_id)
      setAccount(user)
    }).catch(err => { if (active && err.status !== 401) setError(err.message) })
    const timer = setInterval(() => {
      getAccount().then(user => { if (active) setAccount(user) }).catch(() => {})
    }, 60000)
    return () => {
      active = false
      clearInterval(timer)
      window.removeEventListener('session-ended', clear)
    }
  }, [signedIn])

  if (!signedIn) return <Login onLogin={() => setSignedIn(true)} />
  const bar = <div className="mb-4">
    <div className="flex flex-wrap items-center justify-end gap-2">
      {account?.configured === 1 && <Button variant="secondary" icon={BellRing} onClick={() => setEditing(!editing)}>
        {editing ? t('nav_dashboard') : t('nearby_alerts')}
      </Button>}
      <Button variant="ghost" icon={LogOut} onClick={async () => {
        try { await logout() } catch (err) { setError(err.message) }
        clear()
      }}>{t('sign_out')}</Button>
    </div>
    {account?.alerts.map(alert => <p key={alert.id} role="status" className="mt-3 rounded-xl bg-goldtint p-3 text-sm text-forest">
      {alert.message}
    </p>)}
  </div>
  if (account?.configured && !editing && crop) return <Workspace initialCrop={crop} accountBar={bar} />
  return <main className="mx-auto max-w-5xl p-5">
    <div className="mb-3 flex"><LanguageSelect /></div>
    {bar}
    {error && <p role="alert">{error}</p>}
    {!account && !error && <Loading />}
    {account && (editing || !account.configured
      ? <LocationForm account={account} onSave={user => { setAccount(user); setEditing(false) }} />
      : <CropForm location={account} onSaved={saved => setCrop(saved.crop_id)} />)}
  </main>
}
