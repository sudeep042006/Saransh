import { Component } from 'react'
import { Notice } from './WorkspaceUI'

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    if (typeof console !== 'undefined' && console.error) {
      console.error('Saransh component error:', error, info)
    }
  }

  render() {
    if (this.state.error) {
      const message = this.state.error?.message || 'An unexpected rendering error occurred.'
      return (
        <Notice tone="error">
          {this.props.title ? `${this.props.title}: ` : ''}{message}{' '}
          <button
            type="button"
            className="button button-outline"
            onClick={() => {
              this.setState({ error: null })
              this.props.onReset?.()
            }}
          >
            Retry
          </button>
        </Notice>
      )
    }
    return this.props.children
  }
}

