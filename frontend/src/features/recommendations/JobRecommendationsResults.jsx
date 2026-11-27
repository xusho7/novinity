function SkillBadges({ items, development = false }) {
  return (
    <ul className={`recommendation-badges${development ? ' recommendation-badges-development' : ''}`} role="list">
      {items.map((item, index) => <li key={index}>{item}</li>)}
    </ul>
  )
}

function RecommendationCard({ recommendation: {
  title, reasons, matching_skills: skills, limitations, skills_to_develop: development,
} }) {
  return (
    <li className="recommendation-card">
      <div className="recommendation-card-heading">
        <span className="recommendation-icon" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
            strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="7" width="18" height="13" rx="2" />
            <path d="M8 7V5a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M3 12h18m-9-1v3" />
          </svg>
        </span>
        <h4>{title}</h4>
      </div>

      <div className="recommendation-card-body">
        <div className="recommendation-reasons">
          <h5>Why this role?</h5>
          <p>{reasons.map(({ reason }) => reason).join(' ')}</p>
        </div>

        <div className="recommendation-skills">
          <div>
            <h5>Skills you have</h5>
            <SkillBadges items={skills.map(({ skill }) => skill)} />
          </div>
          {development?.length > 0 && (
            <div>
              <h5>Skills to develop</h5>
              <SkillBadges items={development} development />
            </div>
          )}
        </div>

        {limitations?.length > 0 && (
          <div className="recommendation-limitations">
            <h5>Qualification limitations</h5>
            <ul>
              {limitations.map((limitation, index) => <li key={index}>{limitation}</li>)}
            </ul>
          </div>
        )}
      </div>
    </li>
  )
}

export default function JobRecommendationsResults({ recommendations, mock }) {
  return (
    <section className="resume-analysis-results job-recommendations-results" aria-labelledby="job-recommendations-heading">
      <h3 id="job-recommendations-heading">AI Job Recommendations</h3>
      {mock && <p>Mock results</p>}
      <p>These job titles are based on your approved resume. Actual openings and eligibility depend on the employer.</p>
      {recommendations.length ? (
        <ol className="recommendation-cards" role="list">
          {recommendations.map((recommendation, index) => (
            <RecommendationCard key={index} recommendation={recommendation} />
          ))}
        </ol>
      ) : <p>The approved resume did not provide enough evidence to recommend a job title.</p>}
    </section>
  )
}
