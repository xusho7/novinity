// A configured empty value is intentional and takes precedence over the legacy name.
export function frontendSetting(env, name, prefix = 'VITE_') {
  const preferred = `${prefix}NOVINITY_${name}`
  return Object.hasOwn(env, preferred) ? env[preferred] : env[`${prefix}CAREERFORGE_${name}`]
}
