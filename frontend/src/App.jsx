import React, { useState, useEffect } from 'react'

// Adjust backend endpoint URLs. Docker compose translates this, locally it connects to localhost:8000
const API_BASE = 'http://localhost:8000/api/v1'

export default function App() {
  const [activeTab, setActiveTab] = useState('simulator')
  const [alerts, setAlerts] = useState([])
  const [digests, setDigests] = useState([])
  
  // Console logs mock terminal state
  const [consoleLogs, setConsoleLogs] = useState([
    { timestamp: new Date().toLocaleTimeString(), text: 'System initial client connection verified.', type: 'info' }
  ])

  // Simulator Form State
  const [formData, setFormData] = useState({
    service: 'auth-service',
    event_type: 'token_validation_failure',
    severity: 'WARNING',
    message: 'Auth server token verification timeout.',
    failSlack: false,
    failEmail: false
  })
  
  // Submit state trackers
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isStorming, setIsStorming] = useState(false)
  const [isSummarizing, setIsSummarizing] = useState(false)

  // Append entry helper for mock terminal log
  const pushLog = (text, type = 'info') => {
    setConsoleLogs(prev => [
      { timestamp: new Date().toLocaleTimeString(), text, type },
      ...prev.slice(0, 49) // Keep last 50 logs
    ])
  }

  // Poll database content every 3 seconds to update lists
  useEffect(() => {
    fetchAlerts()
    fetchDigests()
    const interval = setInterval(() => {
      fetchAlerts()
      fetchDigests()
    }, 3000)
    return () => clearInterval(interval)
  }, [])

  const fetchAlerts = async () => {
    try {
      const response = await fetch(`${API_BASE}/alerts?limit=50`)
      if (response.ok) {
        const data = await response.json()
        setAlerts(data)
      }
    } catch (e) {
      // Quiet connection issues to avoid console spamming when docker is booting up
    }
  }

  const fetchDigests = async () => {
    try {
      const response = await fetch(`${API_BASE}/digests?limit=10`)
      if (response.ok) {
        const data = await response.json()
        setDigests(data)
      }
    } catch (e) {
      // Quiet connection issues
    }
  }

  // Handle single alert ingestion dispatch
  const handleIngestAlert = async (e) => {
    e.preventDefault()
    setIsSubmitting(true)
    pushLog(`Ingesting alert for ${formData.service}...`, 'info')

    // Append mock failure flags to message payload based on checkbox toggles
    let finalMessage = formData.message
    const failureFlags = []
    if (formData.failSlack) failureFlags.push('fail_slack')
    if (formData.failEmail) failureFlags.push('fail_email')
    
    if (failureFlags.length > 0) {
      finalMessage += ` [Injected failures: ${failureFlags.join(', ')}]`
    }

    try {
      const response = await fetch(`${API_BASE}/alerts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          service: formData.service,
          event_type: formData.event_type,
          severity: formData.severity,
          message: finalMessage
        })
      })

      if (response.status === 202) {
        const result = await response.json()
        if (result.status === 'suppressed') {
          pushLog(`Alert suppressed as duplicate. Parent ID: ${result.parent_id}. Suppression Active.`, 'warn')
        } else {
          pushLog(`Alert accepted. Action ID: ${result.alert_id}. Enqueued to Celery.`, 'success')
        }
        fetchAlerts()
      } else {
        const errorText = await response.text()
        pushLog(`Failed to ingest alert: ${errorText}`, 'error')
      }
    } catch (err) {
      pushLog(`Ingestion error: ${err.message}`, 'error')
    } finally {
      setIsSubmitting(false)
    }
  }

  // Trigger storm simulator
  const handleSimulateStorm = async () => {
    setIsStorming(true)
    pushLog('Firing system outage alert storm simulation (12 alerts in parallel)...', 'warn')
    
    try {
      const response = await fetch(`${API_BASE}/alerts/simulate-storm`, {
        method: 'POST'
      })
      if (response.ok) {
        const result = await response.json()
        pushLog(`Storm simulated: 12 events fired. Action returns: ${result.message}`, 'success')
        fetchAlerts()
      } else {
        pushLog('Failed to trigger storm simulation.', 'error')
      }
    } catch (err) {
      pushLog(`Storm error: ${err.message}`, 'error')
    } finally {
      setIsStorming(false)
    }
  }

  // Trigger on-demand AI Storm Summarizer
  const handleTriggerSummary = async () => {
    setIsSummarizing(true)
    pushLog('Requesting on-demand AI storm summarization report...', 'info')
    
    try {
      const response = await fetch(`${API_BASE}/digests/summarize`, {
        method: 'POST'
      })
      if (response.ok) {
        const result = await response.json()
        if (result.status === 'created') {
          pushLog(`AI Digest generated successfully. Digest ID: ${result.digest_id}`, 'success')
          fetchDigests()
        } else {
          pushLog(`Summarizer skipped: ${result.message}`, 'warn')
        }
      } else {
        pushLog('Summarizer execution request failed.', 'error')
      }
    } catch (err) {
      pushLog(`Summarizer request error: ${err.message}`, 'error')
    } finally {
      setIsSummarizing(false)
    }
  }

  // Calculate quick metrics
  const totalAlertsCount = alerts.length
  const dispatchedCount = alerts.filter(a => a.status === 'DISPATCHED').length
  const suppressedCount = alerts.reduce((sum, a) => sum + (a.dup_count || 0), 0)
  const dlqCount = alerts.filter(a => a.status === 'DLQ').length

  return (
    <div className="dashboard-container">
      {/* Header Panel */}
      <header className="header">
        <div className="logo-section">
          <div className="logo-icon">⚡</div>
          <h1 className="logo-title">Alert<span>Forge</span></h1>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '1.5rem' }}>
          <a href="http://localhost:8025" target="_blank" rel="noopener noreferrer" className="btn btn-secondary" style={{ fontSize: '0.85rem', padding: '0.4rem 0.75rem' }}>
            📬 Mailhog Inbox
          </a>
          <div className="system-status">
            <span className="status-dot active"></span>
            Event Engine Running (Docker)
          </div>
        </div>
      </header>

      {/* Main Workspace Grid */}
      <div className="workspace">
        {/* Left Side Navigation Panel */}
        <aside className="sidebar">
          <button 
            className={`sidebar-btn ${activeTab === 'simulator' ? 'active' : ''}`}
            onClick={() => setActiveTab('simulator')}
          >
            🕹️ System Simulator
          </button>
          <button 
            className={`sidebar-btn ${activeTab === 'stream' ? 'active' : ''}`}
            onClick={() => setActiveTab('stream')}
          >
            📋 Telemetry Stream ({alerts.length})
          </button>
          <button 
            className={`sidebar-btn ${activeTab === 'digests' ? 'active' : ''}`}
            onClick={() => setActiveTab('digests')}
          >
            🧠 AI Storm Digests ({digests.length})
          </button>
        </aside>

        {/* Console Viewport */}
        <main className="console-pane">
          {/* Quick Metrics Statistics Banner */}
          <div className="stats-banner">
            <div className="stat-box">
              <div className="stat-label">Telemetry Ingested</div>
              <div className="stat-value primary">{totalAlertsCount}</div>
            </div>
            <div className="stat-box">
              <div className="stat-label">Notifications Sent</div>
              <div className="stat-value success">{dispatchedCount}</div>
            </div>
            <div className="stat-box">
              <div className="stat-label">Deduplicated (Suppressed)</div>
              <div className="stat-value">{suppressedCount}</div>
            </div>
            <div className="stat-box">
              <div className="stat-label">Dead-Letter Queue (DLQ)</div>
              <div className="stat-value danger">{dlqCount}</div>
            </div>
          </div>

          {/* Tab Content 1: System Simulator */}
          {activeTab === 'simulator' && (
            <div className="simulator-layout">
              {/* Form Card */}
              <div className="card">
                <h3 className="card-title">Fire Single Alert</h3>
                <form onSubmit={handleIngestAlert}>
                  <div className="form-group">
                    <label>Target Service</label>
                    <input 
                      type="text" 
                      className="form-input" 
                      value={formData.service}
                      onChange={e => setFormData(prev => ({ ...prev, service: e.target.value }))}
                      required
                    />
                  </div>

                  <div className="form-group">
                    <label>Event Type</label>
                    <input 
                      type="text" 
                      className="form-input" 
                      value={formData.event_type}
                      onChange={e => setFormData(prev => ({ ...prev, event_type: e.target.value }))}
                      required
                    />
                  </div>

                  <div className="form-group">
                    <label>Severity Level</label>
                    <select 
                      className="form-select"
                      value={formData.severity}
                      onChange={e => setFormData(prev => ({ ...prev, severity: e.target.value }))}
                    >
                      <option value="INFO">INFO</option>
                      <option value="WARNING">WARNING</option>
                      <option value="CRITICAL">CRITICAL</option>
                    </select>
                  </div>

                  <div className="form-group">
                    <label>Telemetry Message</label>
                    <textarea 
                      className="form-textarea" 
                      value={formData.message}
                      onChange={e => setFormData(prev => ({ ...prev, message: e.target.value }))}
                      required
                    ></textarea>
                  </div>

                  <div className="form-group">
                    <label style={{ marginBottom: '0.75rem' }}>Inject Failure (For Worker Backoff & DLQ test)</label>
                    <div className="checkbox-group">
                      <label className="checkbox-label">
                        <input 
                          type="checkbox" 
                          checked={formData.failSlack}
                          onChange={e => setFormData(prev => ({ ...prev, failSlack: e.target.checked }))}
                        />
                        Fail Slack Webhook
                      </label>
                      <label className="checkbox-label">
                        <input 
                          type="checkbox" 
                          checked={formData.failEmail}
                          onChange={e => setFormData(prev => ({ ...prev, failEmail: e.target.checked }))}
                        />
                        Fail SMTP Email
                      </label>

                    </div>
                  </div>

                  <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
                    {isSubmitting ? 'Ingesting...' : 'Ingest Incident Alert'}
                  </button>
                </form>
              </div>

              {/* Stress-testing simulator controllers */}
              <div>
                <div className="card">
                  <h3 className="card-title">Stress-Testing Simulator</h3>
                  <p style={{ color: 'var(--text-muted)', marginBottom: '1.25rem', fontSize: '0.9rem' }}>
                    Simulate complex system outages. Generates 12 alerts within seconds containing overlapping signatures to test in-memory Redis deduplication, rate limiters, and AI summarizers.
                  </p>
                  <button 
                    onClick={handleSimulateStorm} 
                    className="btn btn-danger" 
                    style={{ width: '100%', marginBottom: '1rem' }}
                    disabled={isStorming}
                  >
                    {isStorming ? 'Simulating Storm...' : '⚠️ Simulate Outage Storm'}
                  </button>
                </div>

                <div className="card">
                  <h3 className="card-title">On-Demand Summarizer</h3>
                  <p style={{ color: 'var(--text-muted)', marginBottom: '1.25rem', fontSize: '0.9rem' }}>
                    Normally Celery Beat runs the AI storm summarizer cron once every 60 seconds. Force an immediate evaluation and summary generation across the last 5 minutes of logs.
                  </p>
                  <button 
                    onClick={handleTriggerSummary} 
                    className="btn btn-secondary" 
                    style={{ width: '100%' }}
                    disabled={isSummarizing}
                  >
                    {isSummarizing ? 'Compiling Digest...' : '🧠 Run AI Summarization'}
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Tab Content 2: Telemetry Stream logs */}
          {activeTab === 'stream' && (
            <div className="card">
              <h3 className="card-title">Incident Telemetry Log Stream</h3>
              {alerts.length === 0 ? (
                <p style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '2rem' }}>No alerts logged in database. Trigger some in the simulator!</p>
              ) : (
                <div className="alert-list">
                  {alerts.map(a => (
                    <div key={a.id} className="alert-item">
                      <span className="alert-code">ID: {a.id}</span>
                      <div>
                        <span className={`severity-badge ${a.severity.toLowerCase()}`}>
                          {a.severity}
                        </span>
                      </div>
                      <span className="alert-code" style={{ color: 'var(--text-main)' }}>{a.service}</span>
                      <span className="alert-message" title={a.message}>{a.message}</span>
                      <div style={{ textAlign: 'right', display: 'flex', gap: '0.5rem', justifyContent: 'flex-end', alignItems: 'center' }}>
                        {a.dup_count > 0 && (
                          <span className="duplicate-count-badge" title={`${a.dup_count} duplicates suppressed`}>
                            +{a.dup_count} dups
                          </span>
                        )}
                        <span className={`status-badge ${a.status.toLowerCase()}`}>
                          {a.status}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Tab Content 3: AI Digests list */}
          {activeTab === 'digests' && (
            <div className="digest-grid">
              <h3 style={{ display: 'none' }}>AI Storm incident reports list</h3>
              {digests.length === 0 ? (
                <div className="card" style={{ textAlign: 'center', padding: '3rem' }}>
                  <p style={{ color: 'var(--text-muted)' }}>No storm digests compiled yet. Simulate a storm (>= 5 alerts in 5 minutes) and trigger summarization!</p>
                </div>
              ) : (
                digests.map(d => (
                  <div key={d.id} className="digest-card">
                    <div className="digest-header">
                      <h4 style={{ fontWeight: '600', fontSize: '1.05rem', color: 'var(--color-primary)' }}>
                        Incident Summary Report #{d.id}
                      </h4>
                      <span className="digest-time">
                        {new Date(d.created_at).toLocaleString()}
                      </span>
                    </div>
                    <div className="digest-summary-content">
                      {d.summary}
                    </div>
                    <div className="digest-metrics">
                      <span className="metric-tag">
                        Span: {new Date(d.start_time).toLocaleTimeString()} - {new Date(d.end_time).toLocaleTimeString()}
                      </span>
                      {Object.entries(d.severity_distribution || {}).map(([sev, count]) => (
                        <span key={sev} className="metric-tag">
                          {sev}: {count}
                        </span>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {/* Bottom Pane: Telemetry & Ingest Pipeline Log Terminal */}
          <div className="card" style={{ marginTop: '2rem' }}>
            <h4 className="card-title" style={{ fontSize: '0.95rem', marginBottom: '0.75rem' }}>
              Pipeline Telemetry Visual Console
            </h4>
            <div className="console-log-box">
              {consoleLogs.map((log, idx) => (
                <div key={idx} className={`console-line ${log.type}`}>
                  [{log.timestamp}] {log.text}
                </div>
              ))}
            </div>
          </div>
        </main>
      </div>
    </div>
  )
}
