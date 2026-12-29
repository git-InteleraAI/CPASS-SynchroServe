import { useState } from 'react'
import { useAuth } from '../auth/AuthContext'
import CeoPipelineDashboard from '../components/CeoPipelineDashboard'
import UnifiedReviewDashboard from '../components/UnifiedReviewDashboard'
import '../components/CeoPipelineDashboard.css'

export default function L5Home() {
  const { profile } = useAuth()
  const isL5Ceo = profile?.role === 'L5_CEO'
  const [viewMode, setViewMode] = useState('pipeline')

  if (!isL5Ceo) {
    return <UnifiedReviewDashboard level="L5" />
  }

  return (
    <div className={viewMode === 'pipeline' ? 'ceo-shell' : undefined}>
      <nav
        className={`ceo-nav l1-no-print ${viewMode === 'review' ? 'ceo-nav-review' : ''}`.trim()}
        role="tablist"
        aria-label="CEO Dashboard Views"
      >
        <button
          type="button"
          role="tab"
          aria-selected={viewMode === 'pipeline'}
          className={viewMode === 'pipeline' ? 'on' : ''}
          onClick={() => setViewMode('pipeline')}
        >
          Executive Overview
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={viewMode === 'review'}
          className={viewMode === 'review' ? 'on' : ''}
          onClick={() => setViewMode('review')}
        >
          Candidate Records
        </button>
      </nav>

      {viewMode === 'pipeline' ? (
        <CeoPipelineDashboard />
      ) : (
        <UnifiedReviewDashboard level="L5" />
      )}
    </div>
  )
}
