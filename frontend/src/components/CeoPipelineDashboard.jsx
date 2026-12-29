import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import RollingNumber from './RollingNumber'
import './CeoPipelineDashboard.css'

const PIPELINE_COLS = [
  { key: 'total_candidates', label: 'Total Candidates', color: '#14213d' },
  { key: 'not_yet_uploaded', label: 'Not Yet Uploaded', color: '#64748b' },
  { key: 'uploaded', label: 'Uploaded', color: '#5b47d6' },
  { key: 'ch_recommended', label: 'CH Recommended', color: '#0b5aa6' },
  { key: 'cops_verified', label: 'COPS Verified', color: '#0891b2' },
  { key: 'bl_approved', label: 'BL Approved', color: '#16a34a' },
  { key: 'returned', label: 'Returned', color: '#d97706' },
  { key: 'pending', label: 'Pending', color: '#475569' },
]

export default function CeoPipelineDashboard() {
  const [selectedState, setSelectedState] = useState('')
  const [selectedProject, setSelectedProject] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [animConfig, setAnimConfig] = useState({ isInitial: true, duration: 2200 })
  const fetchSeqRef = useRef(0)
  const abortRef = useRef(null)
  const hasLoadedOnceRef = useRef(false)

  const fetchPipeline = useCallback(async (st, proj) => {
    if (abortRef.current) {
      abortRef.current.abort()
    }
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++fetchSeqRef.current

    setLoading(true)
    setError('')
    try {
      const params = {}
      if (st) params.state = st
      if (proj) params.project = proj
      const res = await api('/dashboard/ceo/pipeline', params, { signal: controller.signal })
      if (seq !== fetchSeqRef.current) return
      const isFirst = !hasLoadedOnceRef.current
      hasLoadedOnceRef.current = true
      setAnimConfig({ isInitial: isFirst, duration: isFirst ? 2200 : 1200 })
      setData(res)
    } catch (err) {
      if (controller.signal.aborted || seq !== fetchSeqRef.current) return
      setError(err.message || 'Failed to load executive pipeline metrics.')
    } finally {
      if (seq === fetchSeqRef.current) {
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    fetchPipeline(selectedState, selectedProject)
    return () => {
      if (abortRef.current) {
        abortRef.current.abort()
      }
    }
  }, [selectedState, selectedProject, fetchPipeline])

  const handleStateChange = (e) => {
    setSelectedState(e.target.value)
    setSelectedProject('')
  }

  const handleProjectChange = (e) => {
    setSelectedProject(e.target.value)
  }

  const availableStates = data?.available_states || []
  const availableProjects = data?.available_projects || []
  const overall = data?.overall || {}
  const stateWise = data?.state_wise || []
  const stateWiseTotal = data?.state_wise_total || {}
  const projectWise = data?.project_wise || []
  const projectWiseTotal = data?.project_wise_total || {}
  const stageSummary = data?.stage_summary || []

  const isProjectView = Boolean(selectedState)
  const tableHeading = selectedState && selectedProject
    ? `Project Progress Details — ${selectedProject} (${selectedState})`
    : selectedState
    ? `Project-wise Performance Summary — ${selectedState}`
    : selectedProject
    ? `State-wise Performance Summary — ${selectedProject}`
    : 'State-wise Performance Summary'
  const firstColLabel = isProjectView ? 'Project' : 'State'
  const tableRows = isProjectView ? projectWise : stateWise
  const tableTotal = isProjectView ? projectWiseTotal : stateWiseTotal
  const totalRowLabel = selectedProject
    ? 'Project Total'
    : selectedState
    ? 'State Total'
    : 'Organisation Total'
  const emptyMessage = selectedState && selectedProject
    ? `No pipeline records found for ${selectedProject} in ${selectedState}.`
    : selectedState
    ? `No project pipeline records found for ${selectedState}.`
    : 'No state pipeline records available.'

  return (
    <div className="ceo-main">
      {/* Top Panel: Title & Filters */}
      <section className="ceo-panel ceo-top">
        <div>
          <h1>CPASS Placement Progress Dashboard</h1>
          <p>Organisation-wide, read-only visibility into candidate onboarding, verification and placement approval progress.</p>
        </div>

        <div className="ceo-filters">
          {loading && data && (
            <span className="ceo-updating-pill" role="status" aria-live="polite">
              Updating…
            </span>
          )}
          <label>
            State
            <select
              aria-label="State filter"
              value={selectedState}
              onChange={handleStateChange}
              disabled={loading && !data}
            >
              <option value="">All States</option>
              {availableStates.map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </label>

          <label>
            Project
            <select
              aria-label="Project filter"
              value={selectedProject}
              onChange={handleProjectChange}
              disabled={loading && !data}
            >
              <option value="">All Projects</option>
              {availableProjects.map((proj) => (
                <option key={proj} value={proj}>
                  {proj}
                </option>
              ))}
            </select>
          </label>
        </div>
      </section>

      {/* Error State */}
      {error && (
        <div className="ceo-error-banner" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="ceo-retry-btn"
            onClick={() => fetchPipeline(selectedState, selectedProject)}
          >
            Retry
          </button>
        </div>
      )}

      {/* Loading State */}
      {loading && !data ? (
        <div className="ceo-loading-card">
          <p>Loading executive pipeline metrics…</p>
        </div>
      ) : (
        <>
          {/* Section 1: Overall Pipeline 3-Column KPI Grid */}
          <section aria-label="Executive Summary">
            <h2 className="ceo-section-title">Executive Summary</h2>
            <div className="ceo-cards">
              {PIPELINE_COLS.map((col) => (
                <div key={col.key} className="ceo-card" style={{ '--c': col.color }}>
                  <span>{col.label}</span>
                  <strong>
                    <RollingNumber
                      value={overall[col.key]}
                      duration={animConfig.duration}
                      isInitial={animConfig.isInitial}
                    />
                  </strong>
                </div>
              ))}
            </div>
          </section>

          {/* Section 2: Dynamic Single Pipeline Table */}
          <section aria-label={tableHeading} className="ceo-panel">
            <h2 className="ceo-section-title">{tableHeading}</h2>
            {tableRows.length === 0 ? (
              <div className="ceo-empty-state">{emptyMessage}</div>
            ) : (
              <table className="ceo-table">
                <thead>
                  <tr>
                    <th>{firstColLabel}</th>
                    {PIPELINE_COLS.map((col) => (
                      <th key={col.key}>{col.label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {tableRows.map((row) => {
                    const rowName = isProjectView ? row.project : row.state
                    return (
                      <tr key={rowName}>
                        <td data-l={firstColLabel}>{rowName}</td>
                        {PIPELINE_COLS.map((col) => (
                          <td key={col.key} data-l={col.label}>
                            <RollingNumber
                              value={row[col.key]}
                              duration={animConfig.duration}
                              isInitial={animConfig.isInitial}
                            />
                          </td>
                        ))}
                      </tr>
                    )
                  })}
                </tbody>
                <tfoot>
                  <tr>
                    <td data-l={firstColLabel}>{totalRowLabel}</td>
                    {PIPELINE_COLS.map((col) => (
                      <td key={col.key} data-l={col.label}>
                        <RollingNumber
                          value={tableTotal[col.key]}
                          duration={animConfig.duration}
                          isInitial={animConfig.isInitial}
                        />
                      </td>
                    ))}
                  </tr>
                </tfoot>
              </table>
            )}
          </section>

          {/* Section 3: Stage-wise Candidate Processing Summary */}
          <section aria-label="Stage-wise Candidate Processing Summary" className="ceo-panel">
            <h2 className="ceo-section-title">Stage-wise Candidate Processing Summary</h2>
            <table className="ceo-table">
              <thead>
                <tr>
                  <th>Particulars</th>
                  <th>Total Received</th>
                  <th>Uploaded / Cleared</th>
                  <th>Pending</th>
                  <th>Returned</th>
                </tr>
              </thead>
              <tbody>
                {stageSummary.map((row) => (
                  <tr key={row.particulars}>
                    <td data-l="Particulars">{row.particulars}</td>
                    <td data-l="Total Received">
                      <RollingNumber
                        value={row.total_received}
                        duration={animConfig.duration}
                        isInitial={animConfig.isInitial}
                      />
                    </td>
                    <td data-l="Uploaded / Cleared">
                      <RollingNumber
                        value={row.uploaded_cleared}
                        duration={animConfig.duration}
                        isInitial={animConfig.isInitial}
                      />
                    </td>
                    <td data-l="Pending">
                      <RollingNumber
                        value={row.pending}
                        duration={animConfig.duration}
                        isInitial={animConfig.isInitial}
                      />
                    </td>
                    <td data-l="Returned">
                      {row.returned === null || row.returned === undefined ? (
                        '—'
                      ) : (
                        <RollingNumber
                          value={row.returned}
                          duration={animConfig.duration}
                          isInitial={animConfig.isInitial}
                        />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </div>
  )
}
