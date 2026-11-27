import { useEffect, useRef, useState } from 'react'
import ApplicationsPage from './features/applications/ApplicationsPage.jsx'
import { ApplicationSignIn, ApplicationSignOut, ResetPassword, useApplicationSession } from './features/auth/ApplicationAuth.jsx'
import JobDiscovery from './features/job-discovery/JobDiscovery.jsx'
import RecommendationWorkflow from './features/recommendations/RecommendationWorkflow.jsx'
import { googleCallback, googleRetryMessage } from './features/auth/googleOAuth.js'
import { analysisMode } from './services/resumeAnalysis.js'
import './styles/resumeReview.css'

const pages = [
  { id: 'applications', label: 'Applications' },
  { id: 'ai-career-assistant', label: 'AI Career Assistant' },
]
const assistantPath = 'ai-career-assistant'
const features = [
  {
    id: 'resume-analysis',
    label: 'AI Job Recommendations',
    description: 'Find job titles you could apply for now based on the skills and experience shown in your resume.',
    icon: 'M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h6',
  },
  {
    id: 'job-matching',
    label: 'AI Job Matching & Career Roadmap',
    description: 'Find job openings, compare their mandatory requirements with your resume, and plan your next steps with a personalized career roadmap.',
    icon: 'M3 8h18v12H3z M8 8V4h8v4 M3 13h18 M10 13v2h4v-2',
  },
]
const discoveryPath = `${assistantPath}/job-matching/discover`
const roadmapPath = `${discoveryPath}/roadmap/`
const recommendationPath = `${assistantPath}/resume-analysis`
const recommendationResults = `${recommendationPath}/results`
const retiredMatchingPaths = [`${assistantPath}/job-matching`, `${assistantPath}/job-comparison`]

function currentPage() {
  if (!window.location.hash.startsWith('#/')) return 'home'
  const path = window.location.hash.slice(2)
  if (['guest', 'login', 'signup'].includes(path)) return path
  if (pages.some(({ id }) => id === path)) return path
  if (retiredMatchingPaths.includes(path)) return assistantPath
  if ([recommendationPath, recommendationResults, discoveryPath].includes(path)) return path
  if (path.startsWith(roadmapPath) && /^[1-3]$/.test(path.slice(roadmapPath.length))) return path
  return 'home'
}

function HomePage({ signedIn }) {
  return (
    <>
      <h1 tabIndex={-1}>New Opportunities. Infinite Possibilities.</h1>
      <p className="home-tagline">Find Your Nova.</p>
      <p className="home-lead">Track your applications, find jobs that match your resume, and get personalized recommendations from real job postings.</p>
      <div className="home-actions">
        {signedIn ? <a className="home-primary" href="#/applications">Open Applications</a> : <>
          <a className="home-primary" href="#/guest">Try as Guest</a>
          <a href="#/signup">Create Free Account</a>
        </>}
      </div>
      <div className="home-features">
        <section>
          <h2>Applications Tracker</h2>
          <p>Keep track of where you applied, your progress, and when you expect to hear back. Try it with sample entries, or sign in to save your applications.</p>
        </section>
        <section>
          <h2>AI Career Assistant</h2>
          <p>Discover real job postings that match your skills and experience based on your resume. See how well you meet each job's requirements and get a personalized career roadmap to help you build the skills you're missing.</p>
        </section>
      </div>
    </>
  )
}

function GuestAssistantPreview() {
  return (
    <section className="guest-assistant" aria-labelledby="guest-assistant-heading">
      <div className="guest-assistant-heading">
        <span className="assistant-choice-icon" aria-hidden="true">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
            <rect x="5" y="10" width="14" height="11" rx="2" />
            <path d="M8 10V7a4 4 0 1 1 8 0v3m-4 5v2" />
          </svg>
        </span>
        <div>
          <p className="guest-lock-label">Account required</p>
          <h2 id="guest-assistant-heading">AI Career Assistant</h2>
        </div>
      </div>
      <p>Sign in to review your resume for personal information and approve exactly what AI can see.</p>
      <div className="home-features guest-assistant-features">
        {features.map(({ id, label, description }) => (
          <section key={id}>
            <h3>{label}</h3>
            <p>{description}</p>
            {analysisMode(import.meta.env, id) === 'disabled' && <p className="guest-lock-label">AI results coming soon</p>}
          </section>
        ))}
      </div>
      <div className="home-actions">
        <a className="home-primary" href="#/login">Log In</a>
        <a href="#/signup">Sign Up</a>
      </div>
    </section>
  )
}

export default function App({ applicationAuth } = {}) {
  const [page, setPage] = useState(currentPage)
  const [callback, setCallback] = useState(() => googleCallback(window.location))
  const [oauthError, setOAuthError] = useState('')
  const { ready, account, recovery, leaveRecovery, resetComplete } = useApplicationSession(applicationAuth)
  const authPage = page === 'login' || page === 'signup'
  const roadmapRank = page.startsWith(roadmapPath) ? Number(page.slice(roadmapPath.length)) : null
  const discoveryActive = page === discoveryPath || roadmapRank !== null
  const activePage = account && (authPage || page === 'guest') ? 'applications' : page
  const main = useRef(null)
  const previousPage = useRef(activePage)

  useEffect(() => {
    if (resetComplete) setPage(currentPage())
  }, [resetComplete])

  useEffect(() => {
    if (!callback || !ready || recovery) return
    // Supabase has finished inspecting the callback and restoring its session.
    const next = account ? 'applications' : 'login'
    window.history.replaceState(window.history.state, '', `/#/${next}`)
    setOAuthError(account ? '' : callback.error || googleRetryMessage)
    setPage(next)
    setCallback(null)
  }, [callback, ready, account, recovery])

  useEffect(() => {
    function updatePage() {
      const path = window.location.hash.slice(2)
      if (window.location.hash.startsWith('#/') && retiredMatchingPaths.includes(path)) {
        window.history.replaceState(window.history.state, '', `#/${assistantPath}`)
      }
      setPage(currentPage())
    }
    updatePage()
    window.addEventListener('hashchange', updatePage)
    return () => window.removeEventListener('hashchange', updatePage)
  }, [])

  useEffect(() => {
    if (previousPage.current !== activePage) {
      previousPage.current = activePage
      main.current?.querySelector(':scope > div:not([hidden]) > h1, :scope > div:not([hidden]) > .application-auth > h1')?.focus()
    }
  }, [activePage])

  useEffect(() => {
    if (activePage !== page) {
      window.history.replaceState(window.history.state, '', '#/applications')
      setPage('applications')
    }
  }, [activePage, page])

  if (recovery) {
    return <main className="page">
      <ResetPassword auth={applicationAuth} recovery={recovery} leaveRecovery={leaveRecovery} />
    </main>
  }
  if (callback) {
    return <main className="page"><p role="status">Finishing Google sign-in…</p></main>
  }

  return (
    <div className="page">
      <header className="site-header">
        <a className="brand" href="#/" aria-label="Novinity home">Novinity</a>
        <nav className="page-nav" aria-label="Main navigation">
          {account && pages.map(({ id, label }) => (
            <a key={id} href={`#/${id}`}
              aria-current={activePage === id ? 'page' : activePage.startsWith(`${id}/`) ? 'location' : undefined}>{label}</a>
          ))}
          {account ? <ApplicationSignOut key={account.id} auth={applicationAuth} /> : <>
            <a href="#/login" aria-current={page === 'login' ? 'page' : undefined}>Log In</a>
            <a className="nav-signup" href="#/signup" aria-current={page === 'signup' ? 'page' : undefined}>Sign Up</a>
          </>}
        </nav>
      </header>

      <main className="applications" ref={main}>
        {activePage === 'home' && <div className="home"><HomePage signedIn={Boolean(account)} /></div>}
        {!account && activePage === 'guest' && (
          <div>
            <ApplicationsPage key="guest" />
            <GuestAssistantPreview />
          </div>
        )}
        {account ? (
          <div hidden={activePage !== 'applications'}><ApplicationsPage key={account.id} account={account} /></div>
        ) : (authPage || page === 'applications') && (
          <div><ApplicationSignIn key={page} auth={applicationAuth} ready={ready}
            initialError={page === 'login' ? oauthError : ''}
            resetComplete={page === 'applications' ? resetComplete : null}
            onAuthViewChange={(view) => {
              const target = view === 'signup' ? '#/signup' : '#/login'
              if (window.location.hash === target) return false
              setOAuthError('')
              window.location.hash = target
              return true
            }}
            initialView={page === 'signup' ? 'signup' : 'login'} /></div>
        )}
        {!account && page.startsWith(assistantPath) && (
          <div className="assistant-landing">
            <h1 tabIndex={-1}>AI Career Assistant</h1>
            <p>Log in to get job recommendations or discover matching job openings.</p>
            <div className="home-actions">
              <a className="home-primary" href="#/login">Log In</a>
              <a href="#/guest">Try the tracker as a guest</a>
            </div>
          </div>
        )}
        {account && <div className="assistant-landing" hidden={page !== assistantPath}>
          <h1 tabIndex={-1}>AI Career Assistant</h1>
          <p className="assistant-subtitle">Explore your strengths, discover career opportunities, and prepare for your next role.</p>
          <p className="assistant-instruction">Choose how you'd like to get started.</p>
          <ul className="assistant-choices">
            {features.map(({ id, label, description, icon }) => (
              <li key={id}>
                <a href={`#/${id === 'job-matching' ? discoveryPath : `${assistantPath}/${id}`}`} aria-labelledby={`${id}-choice-title`}
                  aria-describedby={`${id}-choice-description`}>
                  <span className="assistant-choice-icon" aria-hidden="true">
                    <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                      strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                      <path d={icon} />
                    </svg>
                  </span>
                  <h2 id={`${id}-choice-title`}>{label}</h2>
                  <p id={`${id}-choice-description`}>{description}</p>
                  <span className="assistant-choice-arrow" aria-hidden="true">→</span>
                </a>
              </li>
            ))}
            <li className="assistant-coming-soon">
              <div className="assistant-coming-soon-header">
                <span className="assistant-choice-icon" aria-hidden="true">
                  <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                    strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                    <rect x="3" y="5" width="18" height="16" rx="2" />
                    <path d="M16 3v4M8 3v4M3 10h18M8 15h2m4 0h2" />
                  </svg>
                </span>
                <span className="assistant-coming-soon-label">Coming Soon</span>
              </div>
              <h2>AI Job Fairs &amp; Events</h2>
              <p>Discover job fairs, career events, and networking opportunities near you.</p>
            </li>
          </ul>
          <p className="assistant-privacy-note">Review and approve your resume information before AI processing.</p>
        </div>}
        {account && (
          <div key={account.id + discoveryPath} className="assistant-feature" hidden={!discoveryActive}>
            {roadmapRank === null && <h1 tabIndex={-1}>AI Job Matching &amp; Career Roadmap</h1>}
            <JobDiscovery account={account} active={discoveryActive} roadmapRank={roadmapRank}
              roadmapPath={`#/${roadmapPath}`} resultsPath={`#/${discoveryPath}`} />
          </div>
        )}
        {account && (
          <div key={account.id + recommendationPath} className="assistant-feature"
            hidden={page !== recommendationPath && page !== recommendationResults}>
            {page !== recommendationResults && <h1 tabIndex={-1}>AI Job Recommendations</h1>}
            <RecommendationWorkflow account={account} active={page === recommendationPath || page === recommendationResults}
              showResults={page === recommendationResults} />
          </div>
        )}
      </main>

    </div>
  )
}
