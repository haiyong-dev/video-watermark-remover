App({
  globalData: {
    result: null,
    retryLink: '',
    token: '',
    quota: null,
    pendingInviter: ''
  },
  onLaunch(options = {}) {
    if (options && options.query && options.query.inviter) {
      this.globalData.pendingInviter = String(options.query.inviter).trim()
    }
  }
})
