// Fictional source files and fixed examples used exclusively by the opt-in demo.
const budget = 'Category,Amount (USD),Period\nEquipment,12000,Q2\nTravel,2400,Q2\n'
const revision = 'Category,Amount (USD),Period\nEquipment,9500,Q2\nTravel,2400,Q2\n'

const sourceA = { id: 'budget-equipment', documentId: 'budget', filename: 'Northstar_budget.csv', sheet: 'CSV', rows: [2, 2], excerpt: 'Equipment, 12000 USD, Q2' }
const sourceB = { id: 'revision-equipment', documentId: 'revision', filename: 'Northstar_revision.csv', sheet: 'CSV', rows: [2, 2], excerpt: 'Equipment, 9500 USD, Q2' }
const travel = { id: 'budget-travel', documentId: 'budget', filename: 'Northstar_budget.csv', sheet: 'CSV', rows: [3, 3], excerpt: 'Travel, 2400 USD, Q2' }

export function demoDocuments() {
  return [[sourceA, budget], [sourceB, revision]].map(([source, text]) => {
    const file = new Blob([text], { type: 'text/csv' })
    return { id: source.documentId, name: source.filename, format: 'csv', size: file.size, file }
  })
}

export const demoResults = {
  overview: 'Two fictional Q2 planning sheets report the same travel budget and different equipment allocations. The revision gives no approval date or effective date, so the equipment discrepancy needs review.',
  findings: [
    { id: 'equipment', title: 'Equipment allocation differs', text: 'The original budget lists USD 12,000 and the revision lists USD 9,500 for Q2 equipment.', sources: [sourceA, sourceB] },
    { id: 'travel', title: 'Travel allocation is USD 2,400', text: 'The original planning sheet records USD 2,400 for Q2 travel.', sources: [travel] },
    { id: 'exception', title: 'Approval status is unclear', text: 'The revision includes no effective date or indication of approval.', sources: [sourceB] },
  ],
  contradictions: [
    { id: 'equipment', title: 'Q2 equipment allocation', text: 'The same period and category have two reported amounts. Review the revision before deciding which figure applies.', severity: 'Medium', sources: [sourceA, sourceB] },
  ],
  tables: [
    { id: 'comparison', title: 'Q2 equipment comparison', columns: ['Source', 'Amount (USD)', 'Period'], rows: [['Original budget', '12000', 'Q2'], ['Revision', '9500', 'Q2']], sources: [sourceA, sourceB] },
    { id: 'travel', title: 'Travel allocation', columns: ['Category', 'Amount (USD)', 'Period'], rows: [['Travel', '2400', 'Q2']], sources: [travel] },
  ],
}

const examples = {
  'How do the equipment allocations compare?': { text: demoResults.findings[0].text, sources: [sourceA, sourceB], table: demoResults.tables[0] },
  'What is the Q2 travel budget?': { text: demoResults.findings[1].text, sources: [travel] },
  'Does the revision show an approval date?': { text: demoResults.findings[2].text, sources: [sourceB] },
}

export const demoQuestions = Object.keys(examples)

export function demoAnswer(question) {
  const match = demoQuestions.find((example) => example.toLowerCase() === question.toLowerCase())
  return match ? examples[match] : null
}
