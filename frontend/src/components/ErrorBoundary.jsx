import { Component } from 'react'

/** Keeps a map/rendering failure from blanking the whole planner. */
export default class ErrorBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    console.error('UI error:', error, info?.componentStack)
  }

  render() {
    if (this.state.error) {
      return (
        <div className="boundary">
          <p>{this.props.fallback || 'Something went wrong displaying this view.'}</p>
          <button onClick={() => this.setState({ error: null })}>Try again</button>
        </div>
      )
    }
    return this.props.children
  }
}
