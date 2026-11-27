-- Source: datasets/it_job_skills.csv, reviewed subset.
-- Upstream revision: 945a52599a4f6f985ff486533832670a9dfaa8b2
-- Review decisions: datasets/it_job_skills.catalog-review.csv
-- Insert only. All new entries require technical context.
BEGIN;
SET LOCAL lock_timeout = '5s';
LOCK TABLE public.technical_terms IN SHARE ROW EXCLUSIVE MODE;
INSERT INTO public.technical_terms (canonical_term, category, context_keywords, is_ambiguous)
SELECT seed.term, seed.category, seed.context_keywords, seed.is_ambiguous
FROM (VALUES
('MapReduce', 'database', '{database,query,data}'::text[], true),
('Artifactory', 'developer_tools', '{tool,build,testing}'::text[], true),
('JFrog CLI', 'developer_tools', '{tool,build,testing}'::text[], true),
('Groovy', 'programming_language', '{language,compiler,"source code"}'::text[], true),
('Atlassian Suite', 'developer_tools', '{tool,build,testing}'::text[], true),
('ITIL', 'technical_standard', '{standard,specification,design}'::text[], true),
('Entity Framework', 'framework_library', '{framework,library,project}'::text[], true),
('LINQ', 'framework_library', '{framework,library,project}'::text[], true),
('WCAG', 'technical_standard', '{standard,specification,design}'::text[], true),
('ARIA', 'technical_standard', '{standard,specification,design}'::text[], true),
('Android SDK', 'developer_tools', '{tool,build,testing}'::text[], true),
('Android Studio', 'developer_tools', '{tool,build,testing}'::text[], true),
('AppDynamics', 'developer_tools', '{tool,build,testing}'::text[], true),
('SAST', 'cybersecurity', '{security,scan,testing}'::text[], true),
('DAST', 'cybersecurity', '{security,scan,testing}'::text[], true),
('Secure Coding', 'cybersecurity', '{security,scan,testing}'::text[], true),
('CloudFormation', 'cloud_platform', '{cloud,infrastructure,deployment}'::text[], true),
('EC2', 'cloud_platform', '{cloud,infrastructure,deployment}'::text[], true),
('S3', 'cloud_platform', '{cloud,infrastructure,deployment}'::text[], true),
('ARM Templates', 'cloud_platform', '{cloud,infrastructure,deployment}'::text[], true),
('Bitbucket', 'developer_tools', '{tool,build,testing}'::text[], true),
('Solidity', 'programming_language', '{language,compiler,"source code"}'::text[], true),
('UML', 'technical_standard', '{standard,specification,design}'::text[], true),
('BPMN', 'technical_standard', '{standard,specification,design}'::text[], true),
('Chef InSpec', 'infrastructure', '{infrastructure,deployment,configuration}'::text[], true),
('VPC', 'cloud_platform', '{cloud,infrastructure,deployment}'::text[], true),
('G-Code', 'technical_standard', '{standard,specification,design}'::text[], true),
('CAD/CAM', 'technical_standard', '{standard,specification,design}'::text[], true),
('Adobe Creative Suite', 'other_technology', '{platform,tool,development}'::text[], true),
('PCB Design', 'technical_standard', '{standard,specification,design}'::text[], true),
('LAN/WAN', 'networking', '{network,protocol,traffic}'::text[], true),
('Coverage.py', 'developer_tools', '{tool,build,testing}'::text[], true),
('ER Diagrams', 'database', '{database,query,data}'::text[], true),
('Datadog', 'developer_tools', '{tool,build,testing}'::text[], true),
('Embedded C', 'programming_language', '{language,compiler,"source code"}'::text[], true),
('FluentD', 'infrastructure', '{infrastructure,deployment,configuration}'::text[], true),
('Hibernate', 'framework_library', '{framework,library,project}'::text[], true),
('J2EE', 'framework_library', '{framework,library,project}'::text[], true),
('JUnit', 'framework_library', '{framework,library,project}'::text[], true),
('Unreal Engine', 'other_technology', '{platform,tool,development}'::text[], true),
('GitLab CI', 'developer_tools', '{tool,build,testing}'::text[], true),
('IDS/IPS', 'networking', '{network,protocol,traffic}'::text[], true),
('XCode', 'developer_tools', '{tool,build,testing}'::text[], true),
('Istio', 'infrastructure', '{infrastructure,deployment,configuration}'::text[], true),
('JaCoCO', 'developer_tools', '{tool,build,testing}'::text[], true),
('Anypoint Platform', 'cloud_platform', '{cloud,infrastructure,deployment}'::text[], true),
('New Relic', 'developer_tools', '{tool,build,testing}'::text[], true),
('Octopus Deploy', 'developer_tools', '{tool,build,testing}'::text[], true),
('OpenShift', 'infrastructure', '{infrastructure,deployment,configuration}'::text[], true),
('OpenStack', 'infrastructure', '{infrastructure,deployment,configuration}'::text[], true),
('PL/SQL', 'database', '{database,query,data}'::text[], true),
('Oracle SQL Developer', 'database', '{database,query,data}'::text[], true),
('TestNG', 'framework_library', '{framework,library,project}'::text[], true),
('Visualforce', 'other_technology', '{platform,tool,development}'::text[], true),
('SOQL', 'database', '{database,query,data}'::text[], true),
('SharePoint Framework', 'other_technology', '{platform,tool,development}'::text[], true),
('SonarQube', 'developer_tools', '{tool,build,testing}'::text[], true),
('Splunk Enterprise Security', 'cybersecurity', '{security,scan,testing}'::text[], true),
('Security Information and Event Management (SIEM)', 'cybersecurity', '{security,scan,testing}'::text[], true),
('T-SQL', 'database', '{database,query,data}'::text[], true),
('SSRS', 'database', '{database,query,data}'::text[], true),
('SSIS', 'database', '{database,query,data}'::text[], true),
('TeamCity', 'developer_tools', '{tool,build,testing}'::text[], true),
('HashiCorp Vault', 'infrastructure', '{infrastructure,deployment,configuration}'::text[], true),
('WordPress', 'framework_library', '{framework,library,project}'::text[], true),
('XL Deploy', 'developer_tools', '{tool,build,testing}'::text[], true),
('Zabbix', 'infrastructure', '{infrastructure,deployment,configuration}'::text[], true)
) AS seed(term, category, context_keywords, is_ambiguous)
WHERE NOT EXISTS (
    SELECT 1 FROM public.technical_terms AS existing
    CROSS JOIN LATERAL unnest(array_prepend(existing.canonical_term, existing.aliases)) AS names(name)
    WHERE lower(regexp_replace(btrim(names.name), '[[:space:]]+', ' ', 'g')) =
          lower(regexp_replace(btrim(seed.term), '[[:space:]]+', ' ', 'g'))
)
ON CONFLICT (lower(canonical_term)) DO NOTHING
RETURNING id, canonical_term, category, aliases, context_keywords, is_ambiguous;
COMMIT;
