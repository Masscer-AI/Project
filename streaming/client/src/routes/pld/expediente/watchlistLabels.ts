const LIST_LABELS: Record<string, string> = {
  onu_csnu: "ONU",
  sat_69b: "SAT 69-B",
  sat_69b_bis: "SAT 69-B Bis",
  sat_69_firmes: "SAT 69 firmes",
  sat_69_no_localizados: "SAT 69 no localizados",
  sat_69_exigibles: "SAT 69 exigibles",
  sat_69_sentencias: "SAT 69 sentencias",
  sat_69_csd: "SAT 69 CSD",
  sat_69_cancelados: "SAT 69 cancelados",
  sat_69_entes: "SAT 69 entes públicos",
  ofac_sdn: "OFAC SDN",
  ofac_cons: "OFAC consolidada",
  uk_uksl: "Reino Unido",
  eu_fsf: "Unión Europea",
  ca_sema: "Canadá",
  mx_pep: "PEP de México",
};

export function watchlistLabel(slug: string, name?: string): string {
  const named = (name || "").trim();
  if (named) return named;
  if (slug.startsWith("org_list:")) return slug;
  return LIST_LABELS[slug] || slug;
}
