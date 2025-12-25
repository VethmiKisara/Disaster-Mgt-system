(function () {
  function setAuth() {
    try {
      localStorage.setItem('dw_auth', '1');
    } catch (e) {
      // ignore
    }
  }

  function redirectToDashboard() {
    window.location.href = '/#dashboard';
  }

  window.addEventListener('DOMContentLoaded', function () {
    const loginForm = document.getElementById('login-form');
    const signupForm = document.getElementById('signup-form');

    if (loginForm) {
      loginForm.addEventListener('submit', function (e) {
        e.preventDefault();
        setAuth();
        redirectToDashboard();
      });
    }

    if (signupForm) {
      signupForm.addEventListener('submit', function (e) {
        e.preventDefault();
        setAuth();
        redirectToDashboard();
      });
    }
  });
})();
