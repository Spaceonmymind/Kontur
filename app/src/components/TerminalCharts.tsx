import { useId, useState, type ReactNode } from 'react'

export function ChartPanel({ title, subtitle, columns, rows, children, action }: {
  title: string
  subtitle?: string
  columns: string[]
  rows: (string | number)[][]
  children: ReactNode
  action?: ReactNode
}) {
  const [showData, setShowData] = useState(false)
  const id = useId()
  return <section className="chart-panel" aria-labelledby={id}>
    <div className="chart-heading">
      <div><h3 id={id}>{title}</h3>{subtitle && <p>{subtitle}</p>}</div>
      <div className="chart-actions">{action}<button className="text-button" onClick={() => setShowData((value) => !value)} aria-expanded={showData}>{showData ? 'График' : 'Данные'}</button></div>
    </div>
    {showData ? <div className="chart-data-table table-scroll">
      <table><thead><tr>{columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </div> : <div className="chart-canvas">{children}</div>}
  </section>
}
